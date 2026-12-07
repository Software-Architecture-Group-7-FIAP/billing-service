# billing-service

Microsserviço de **Orçamento e Pagamento** do sistema da oficina mecânica (Tech Challenge SOAT, Fase 4).

Responsabilidades: orçamento da OS com aprovação pelo cliente em página pública, pagamento pelo Mercado Pago (Checkout Pro) e compensações (cancelamento e reembolso). Participa da saga orquestrada pelo os-service e avisa cada decisão do cliente.

## Stack

| Item | Escolha |
|---|---|
| Linguagem | Python 3.12 |
| Framework | FastAPI + Uvicorn |
| Ambiente e dependências | [uv](https://docs.astral.sh/uv/) (`uv.lock`) |
| Tarefas | [poethepoet](https://poethepoet.natn.io/): os mesmos comandos rodam local e na CI |
| Qualidade | ruff, pytest + pytest-cov (gate de 80%) |
| Banco | Amazon DynamoDB (single-table, on-demand) |
| Pagamento | Mercado Pago Checkout Pro via REST (`httpx`); simulador no ambiente local |
| Testes do adapter | [moto](https://docs.getmoto.org/) (DynamoDB em memória) |

## Executar localmente

Pré-requisitos: `uv` e Docker.

```bash
uv sync                  # cria .venv com Python 3.12 e as dependências
uv run poe check         # lint + formatação + testes com cobertura
uv run uvicorn billing_service.main:app --reload   # API em http://localhost:8000/docs
```

## Tarefas

| Comando | O que faz |
|---|---|
| `uv run poe lint` | `ruff check` |
| `uv run poe format-check` | Confere a formatação |
| `uv run poe format` | Formata o código |
| `uv run poe test` | pytest com cobertura (falha abaixo de 80%) |
| `uv run poe manifests` | Valida a renderização dos overlays Kustomize |
| `uv run poe security` | Bandit e pip-audit |
| `uv run poe check` | lint + formatação + segurança + testes + manifests |
| `uv run poe cluster-local` | Cria o cluster k3d `auto-shop` (uma vez por máquina) |
| `uv run poe deploy-local` | Builda a imagem, importa no k3d e aplica `k8s/overlays/local` |
| `uv run poe undeploy-local` | Remove os recursos do serviço do cluster local |

## Imagem Docker

```bash
docker build -t billing-service:local .
docker run --rm -p 8000:8000 billing-service:local
```

Imagem multi-stage, roda com usuário não-root (UID 10001) e tem healthcheck em `/health/live`.

## Kubernetes

```
k8s/
  base/                 Deployment, Service, HPA (comuns a todos os ambientes)
  overlays/local/       namespace auto-shop-local, imagem billing-service:local (k3d), ingress /local/billing-service,
                        DynamoDB Local em memória + initContainer que cria a tabela, simulador de pagamento
  overlays/hml/         namespace auto-shop-hml, ingress /hml/billing-service (imagem injetada pelo CD)
  overlays/prod/        namespace auto-shop-prod, ingress /prod/billing-service (imagem injetada pelo CD)
```

- **Deployment**: sem `replicas` (o HPA é a única fonte de escala), probes de liveness/readiness, `requests`/`limits`, usuário não-root, sistema de arquivos somente leitura (`/tmp` em `emptyDir`), sem token de ServiceAccount.
- **Service**: ClusterIP, porta 80 -> 8000. Outros serviços chamam `http://billing-service`.
- **HPA**: 1 a 3 pods, alvo de 70% de CPU (o k3s já inclui o metrics-server).
- **Ingress** (Traefik): `/<ambiente>/billing-service/*` vai para o Service. Um Middleware remove o prefixo, e o ConfigMap define `UVICORN_ROOT_PATH` para o Swagger funcionar atrás dele.
- **ConfigMap**: gerado por overlay (`configMapGenerator`); o hash no nome reinicia os pods quando a configuração muda.

Ambiente local com [k3d](https://k3d.io) (k3s dentro do Docker, a mesma distribuição usada na AWS):

```bash
uv run poe cluster-local    # uma vez por máquina
uv run poe deploy-local
kubectl --context k3d-auto-shop -n auto-shop-local get pods,svc,hpa,ingress
curl http://localhost:8080/local/billing-service/health/ready
```

As tarefas fixam `--context k3d-auto-shop`, então nunca atingem outro cluster configurado no `kubectl`.

## Orçamento e pagamento

```
Aguardando aprovação -> Recusado
                     -> Aguardando pagamento -> Pago -> Reembolsado
                                             -> Pagamento recusado
Cancelado (compensação): a partir de qualquer estado não pago e ainda aberto
```

- **Um orçamento corrente por OS.** Criar de novo devolve o que está aberto (aguardando aprovação, aguardando pagamento ou pago). Se o corrente já terminou, cria outro. O total é recalculado das linhas; o total recebido é ignorado.
- **Link de aprovação:** token aleatório na URL, guardado só como sha256, com validade de 7 dias. Repetir a criação emite mais um link para o mesmo orçamento.
- **Confirmação:** o retorno do checkout e o webhook chamam o mesmo caso de uso. Os dois só informam um id; o serviço consulta `GET /v1/payments/{id}` com a própria credencial e confere o orçamento e o valor. Por isso não há validação de `x-signature`. Pagamentos de teste do Mercado Pago não enviam webhook: em hml a confirmação vem do retorno.
- **Pagamento fora de hora:** aprovado depois do cancelamento ou da recusa, ou em duplicidade, é reembolsado automaticamente.
- **Reembolso:** total e idempotente por pagamento. Se o Mercado Pago falhar, a resposta é 502 e o orçamento continua `Pago`. Se o pagamento já foi devolvido pelo painel, só atualiza o orçamento. Em hml, a API de reembolso devolve 401 para o vendedor de teste ([limitação relatada](https://github.com/mercadopago/sdk-nodejs/issues/419)): devolva pelo painel da conta de teste e chame o endpoint de novo.
- **Simulador:** `BILL_PAYMENT_PROVIDER=simulator` troca o checkout por uma página com Aprovar/Recusar. A aplicação não sobe com ele fora do ambiente `local`.

## Modelo de dados (DynamoDB)

Uma tabela por ambiente (`auto-shop-billing-<ambiente>`), chaves `PK`/`SK` e um índice `GSI1` para a listagem.

| Entidade | PK | SK | GSI1PK / GSI1SK |
|---|---|---|---|
| Orçamento (linhas, status e pagamento embutidos) | `BUDGET#<id>` | `META` | `BUDGETS` / criação |
| Orçamento corrente da OS | `ORDER#<os>` | `CURRENT` | - |
| Link de aprovação | `APPROVAL#<sha256>` | `META` | - |
| Outbox de eventos | `OUTBOX` | `<ocorrido em>#<id>` | - |

Por que DynamoDB: o orçamento é um documento lido e gravado inteiro, sempre por chave; a escrita condicional pelo status resolve a concorrência entre retorno, webhook e cancelamento; custo zero parado.

## Mensageria (saga)

O os-service é o orquestrador (ADR no README dele). Este serviço consome comandos da fila `auto-shop-billing-<ambiente>.fifo` e publica eventos no tópico `auto-shop-events-<ambiente>.fifo`.

| Comando recebido | Efeito | Resposta |
|---|---|---|
| `CreateBudget` | Cria o orçamento da saga (um só, mesmo se o comando repetir) | `BudgetCreated`, com o link de aprovação |
| `CloseBudget` (compensação) | Cancela se não foi pago, reembolsa se foi | `BudgetClosed` |

Eventos por decisão do cliente: `BudgetApproved`, `BudgetRejected`, `BudgetPaid`, `PaymentRefused`.

- Ordem por OS (FIFO, grupo = id da OS). Comandos são idempotentes; falha repete 5 vezes e vai para a DLQ.
- Reembolso recusado pelo provedor deixa o orçamento `Pago` e o comando na DLQ. Depois de devolver o valor pelo painel do Mercado Pago, o redrive da DLQ conclui a saga.
- A resposta é publicada antes de apagar o comando. Os eventos são gravados no outbox na mesma transação do orçamento e publicados em seguida; uma varredura a cada 30 s cobre a queda do pod.
- O consumidor roda numa thread do processo da API, para economizar pods no nó único.

## Endpoints

Admin: `Authorization: Bearer <JWT>` emitido pelo `POST /auth/login` do os-service. Interno: header `X-Internal-Token`. As rotas `/public/*` também são expostas em HTTPS pelo API Gateway do `k8s-infra`.

| Método | Caminho | Auth | Descrição |
|---|---|---|---|
| GET | `/health/live`, `/health/ready` | - | Health (não acessa DynamoDB nem Mercado Pago) |
| GET | `/docs` | - | Swagger UI |
| GET | `/budgets`, `/budgets/{id}` | admin | Listar e detalhar orçamentos |
| POST | `/internal/budgets` | interno | Cria o orçamento da OS e devolve o link de aprovação |
| GET | `/internal/budgets/{os}` | interno | Orçamento corrente da OS |
| POST | `/internal/budgets/{os}/cancel` | interno | Compensação: cancela (409 se pago) |
| POST | `/internal/budgets/{os}/refund` | interno | Compensação: reembolso total |
| GET | `/public/budgets/{token}` | link | Página do orçamento |
| POST | `/public/budgets/{token}/approve`, `/reject` | link | Aprova (redireciona ao checkout) ou recusa |
| GET | `/public/payments/return` | - | Retorno do checkout |
| POST | `/public/webhooks/mercadopago` | - | Notificação do Mercado Pago |

## Infra (Terraform)

`infra/terraform` (state `billing-service/fase4/infra.tfstate`), lendo `/auto-shop/platform/node-role-name` do `k8s-infra`:

- Tabelas `auto-shop-billing-hml` e `auto-shop-billing-prod` (on-demand, sem PITR).
- SSM por ambiente em `/auto-shop/billing-service/<ambiente>/`: `internal-token` e `mp-access-token` (SecureString).
- Fila de comandos e DLQ por ambiente (FIFO, retenção de 14 dias, criptografia SSE-SQS).
- Policy na role do nó: DynamoDB só nas duas tabelas, consumo da própria fila, publicação no tópico, parâmetros próprios, `jwt-secret` e `events-topic-arn` do os-service e `/auto-shop/platform/gateway-url`.

Aplicação manual (CloudShell): `terraform -chdir=infra/terraform init && terraform -chdir=infra/terraform apply`.

**Credencial do Mercado Pago:** o Terraform cria `mp-access-token` com um placeholder. Grave o Access Token de teste pelo console (Parameter Store > Edit). Trocar o placeholder vale na hora; trocar uma credencial já em uso exige reiniciar os pods.

## Observabilidade

New Relic em hml e prod (`newrelic.ini`); no k3d o agente não sobe. `python -m billing_service.server` lê a license key no SSM e inicia o uvicorn com o agente. Sem a chave, o serviço sobe normalmente.

- **Trace pela mensageria**: cada mensagem leva os cabeçalhos W3C no campo `trace`, gravados junto com o outbox. O consumidor abre uma transação no mesmo trace. Uma saga tem vários traces, um por ação humana; `saga_id` e `service_order_id` juntam todos.
- **Logs JSON** no stdout e no New Relic, com `trace.id` e, durante o consumo de mensagens, `saga_id`.
- **Privacidade**: URL, texto das exceções e corpo das requisições não são enviados.
- O script de navegador do New Relic fica desligado: ele enviaria a URL do orçamento, que tem um token.

## CI/CD

Workflow reutilizável `python-service-ci.yml` (repo `.github`):

| Evento | Jobs |
|---|---|
| Pull request | lint, testes (gate 80%), render dos manifests, `docker build`, Sonar |
| Push em `develop` | os mesmos + push da imagem `ghcr.io/software-architecture-group-7-fiap/billing-service:sha-<commit>` + deploy no environment `hml` |
| Push em `main` | os mesmos + Sonar da `main` + deploy no environment `prod` |

O deploy assume a role AWS `auto-shop-github-deploy` via OIDC (sem secrets), lê o kubeconfig no SSM, aplica `k8s/overlays/<ambiente>` com a imagem do commit, espera o rollout e faz smoke test em `http://<ip-da-plataforma>/<ambiente>/billing-service/health/ready`. A plataforma precisa estar ligada (workflow `platform` no `k8s-infra`).

## Fluxo de branches

- `develop`: homologação (deploy automático em `auto-shop-hml`)
- `main`: produção (deploy automático em `auto-shop-prod`)
- As duas são protegidas; toda mudança entra por Pull Request. Environment `hml` só aceita `develop`; `prod` só aceita `main`.
