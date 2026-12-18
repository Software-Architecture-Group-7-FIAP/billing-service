# billing-service

[![Quality gate](https://sonarcloud.io/api/project_badges/measure?project=Software-Architecture-Group-7-FIAP_billing-service&metric=alert_status)](https://sonarcloud.io/summary/overall?id=Software-Architecture-Group-7-FIAP_billing-service) [![Cobertura](https://sonarcloud.io/api/project_badges/measure?project=Software-Architecture-Group-7-FIAP_billing-service&metric=coverage)](https://sonarcloud.io/summary/overall?id=Software-Architecture-Group-7-FIAP_billing-service)

Microsserviço de **Orçamento e Pagamento** do sistema da oficina mecânica (Tech Challenge SOAT, Fase 4).

Responsabilidades: orçamento da OS com aprovação pelo cliente em página pública, pagamento pelo Mercado Pago (Checkout Pro) e compensações (cancelamento e reembolso). Participa da saga orquestrada pelo os-service e avisa cada decisão do cliente.

Visão geral do sistema: [arquitetura da Fase 4](https://github.com/Software-Architecture-Group-7-FIAP/.github/blob/main/docs/arquitetura.md).

## Arquitetura

Hexagonal: o domínio não conhece FastAPI, banco nem filas. Os casos de uso dependem de interfaces (`ports`), e os adaptadores as implementam.

```mermaid
flowchart LR
    gw([API Gateway]) --> api
    subgraph svc[billing-service]
        api[api<br/>rotas REST e páginas do cliente] --> app[application<br/>orçamentos, pagamentos, comandos]
        msg[messaging<br/>consumidor SQS] --> app
        app --> dom[domain<br/>orçamento]
        app --> ports{{ports}}
        ports --> ddb[dynamo<br/>orçamentos e outbox] & pay[payments<br/>Mercado Pago ou simulador]
    end
    ddb --> tab[(DynamoDB)]
    pay -- REST --> mp([Mercado Pago])
    q[[fila auto-shop-billing]] --> msg
    svc -- eventos --> sns{{SNS auto-shop-events}}
```

| Pasta (`src/billing_service`) | Conteúdo |
|---|---|
| `domain` | Entidades imutáveis, regras e transições de status |
| `application` | Casos de uso, mensagens da saga e interfaces (`ports.py`) |
| `adapters` | Implementações: DynamoDB, filas, Mercado Pago, JWT |
| `api` | Rotas, validação de entrada e tradução dos erros |
| `runtime.py`, `server.py`, `telemetry.py` | Montagem das dependências, partida do container e New Relic |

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
| `uv run poe openapi` | Atualiza `docs/openapi.json` |
| `uv run poe check` | lint + formatação + segurança + testes + manifests |
| `uv run poe cluster-local` | Cria o cluster k3d `auto-shop` (uma vez por máquina) |
| `uv run poe deploy-local` | Builda a imagem, importa no k3d e aplica `k8s/overlays/local` |
| `uv run poe undeploy-local` | Remove os recursos do serviço do cluster local |

## Testes e cobertura

`uv run poe test` roda tudo e falha abaixo de 80% de cobertura. A CI repete o teste em todo PR e envia o resultado ao Sonar: [relatório de cobertura](https://sonarcloud.io/component_measures?id=Software-Architecture-Group-7-FIAP_billing-service&metric=coverage).

Organização: `tests/unit` (domínio e Mercado Pago), `tests/api` (rotas, pagamento e concorrência) e `tests/messaging` (comandos da saga).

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
- **Confirmação:** o retorno do checkout e o webhook chamam o mesmo caso de uso. Os dois só informam um id; o serviço consulta `GET /v1/payments/{id}` com a própria credencial e confere o orçamento e o valor. Por isso não há validação de `x-signature`. Em hml o webhook também chega para os pagamentos de teste.
- **Um pagamento recusado (`rejected`) encerra o orçamento** e compensa a saga na hora: é o caminho de falha do desafio, e as peças não ficam presas esperando outra tentativa. O cliente pede um novo orçamento. `cancelled` não conta como recusa, porque também é Pix ou boleto expirado: o orçamento continua aguardando e o mesmo link serve para pagar de novo. Se ele insistir no mesmo checkout e o segundo cartão passar, o valor é devolvido (item abaixo).
- **Pagamento fora de hora:** aprovado depois do cancelamento ou da recusa, ou em duplicidade, é reembolsado automaticamente.
- **Reembolso:** total e idempotente por pagamento. Se o Mercado Pago falhar, a resposta é 502 e o orçamento continua `Pago`. Se o pagamento já foi devolvido pelo painel, só atualiza o orçamento. Em hml o reembolso automático já funcionou (OS 35, 2026-12-08), mas a API também já devolveu 401 para o vendedor de teste ([limitação relatada](https://github.com/mercadopago/sdk-nodejs/issues/419)). Nesse caso, devolva pelo painel da conta de teste e chame o endpoint de novo.
- **Páginas do cliente:** mesmo visual do [frontend](https://github.com/Software-Architecture-Group-7-FIAP/frontend). `BILL_SITE_URL` (opcional) é o endereço dele, usado no link "Acompanhar o reparo" depois do pagamento. O retorno do checkout não mostra valor, nome nem OS, porque o id do pagamento pode ser adivinhado.
- **Valor ou moeda diferente do orçamento:** não paga a OS. Se o pagamento está aprovado, é devolvido, como o pagamento fora de hora; nos outros status é ignorado, com aviso no log. Só `BRL` é aceito. Não acontece no fluxo normal, porque valor e moeda vêm da preferência criada aqui.
- **`BILL_MP_SANDBOX` fica `false` também em hml:** com credencial de teste, o `init_point` já abre o checkout de teste.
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

Swagger:

- [Sempre disponível](https://petstore.swagger.io/?url=https://raw.githubusercontent.com/Software-Architecture-Group-7-FIAP/billing-service/main/docs/openapi.json), só para leitura. Usa o `docs/openapi.json`, e um teste garante que ele acompanha o código.
- [hml](https://api.oficina-workshop.com.br/hml/billing-service/docs) e [prod](https://api.oficina-workshop.com.br/prod/billing-service/docs), com a plataforma ligada.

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
| GET, POST | `/public/simulator/{id}[/{resultado}]` | - | Simulador de pagamento (só no ambiente local) |

## Infra (Terraform)

`infra/terraform` (state `billing-service/fase4/infra.tfstate`), lendo `/auto-shop/platform/node-role-name` do `k8s-infra`:

- Tabelas `auto-shop-billing-hml` e `auto-shop-billing-prod` (on-demand, sem PITR).
- SSM por ambiente em `/auto-shop/billing-service/<ambiente>/`: `internal-token` e `mp-access-token` (SecureString).
- Fila de comandos e DLQ por ambiente (FIFO, retenção de 14 dias, criptografia SSE-SQS).
- Policy na role do nó: DynamoDB só nas duas tabelas, consumo da própria fila, publicação no tópico, parâmetros próprios, `jwt-secret` e `events-topic-arn` do os-service e `/auto-shop/platform/gateway-url`.

Aplicação pela pipeline: o merge em `develop` que muda o Terraform roda o `plan`, espera aprovação no environment `infra` e aplica exatamente aquele plano.

**Credencial do Mercado Pago:** o Terraform cria `mp-access-token` com um placeholder. Grave o Access Token de teste pelo console (Parameter Store > Edit). Trocar o placeholder vale na hora; trocar uma credencial já em uso exige reiniciar os pods.

## Decisões e riscos aceitos

- **IAM por nó, não por pod.** No k3s todos os pods usam a role da EC2, então um pod de hml consegue ler os segredos de prod e os dos outros serviços. Nomes e valores são separados por ambiente, mas o acesso não. Aceito porque é um nó único, de estudo, sem dados reais; o isolamento por serviço está no backlog.
- **`/internal` e `/docs` respondem no IP público.** O API Gateway não expõe `/internal`, mas a porta 80 da EC2 é aberta, porque o gateway chega por ela. O que protege `/internal` é o `X-Internal-Token` (aleatório, um por serviço e ambiente). Esse trecho é HTTP: o certificado fica na borda.
- **JWT do funcionário em HS256, com segredo compartilhado pelos 3 serviços.** O authorizer do API Gateway só aceita RSA, então cada serviço valida o token. O token do cliente é RS256, emitido pela `lambda-auth`.
- **Rotas `/internal/budgets`:** para operação e testes. A saga usa os mesmos casos de uso pela fila.
- **Prod também usa credencial de teste do Mercado Pago**, gravada à mão no SSM (veja Infra): o projeto não recebe dinheiro real. Sem ela, aprovar um orçamento em prod responde 502.
- **Tabelas sem PITR e sem proteção contra exclusão**, inclusive em prod: ambiente de estudo, sem dados reais.
- **Primeira criação:** o deploy depende do que o Terraform cria. Num PR que muda os dois, o `apply` espera aprovação e o deploy não espera por ele: aplique antes, ou rode o deploy de novo.

## Observabilidade

New Relic em hml e prod (`newrelic.ini`); no k3d o agente não sobe. `python -m billing_service.server` lê a license key no SSM e inicia o uvicorn com o agente. Sem a chave, o serviço sobe normalmente.

- **Trace pela mensageria**: cada mensagem leva os cabeçalhos W3C no campo `trace`, gravados junto com o outbox. O consumidor abre uma transação no mesmo trace. Uma saga tem vários traces, um por ação humana; `saga_id` e `service_order_id` juntam todos. Todos os traces são guardados, sem amostragem.
- **Logs JSON** no stdout e no New Relic, com `trace.id` e, durante o consumo de mensagens, `saga_id` (no New Relic, `context.saga_id`).
- **Privacidade**: URL, texto das exceções e corpo das requisições não são enviados.
- O script de navegador do New Relic fica desligado: ele enviaria a URL do orçamento, que tem um token.

## CI/CD

Workflow reutilizável `python-service-ci.yml` (repo `.github`):

| Evento | Jobs |
|---|---|
| Pull request | lint, Bandit e pip-audit, testes (gate 80%), render dos manifests, `docker build`, Sonar |
| Push em `develop` | os mesmos + push da imagem `ghcr.io/software-architecture-group-7-fiap/billing-service:sha-<commit>` + deploy no environment `hml` |
| Push em `main` | os mesmos + Sonar da `main` + deploy no environment `prod` |

O deploy assume a role AWS `auto-shop-github-deploy` via OIDC (sem secrets), lê o kubeconfig no SSM, aplica `k8s/overlays/<ambiente>` com a imagem do commit, espera o rollout e faz smoke test em `http://<ip-da-plataforma>/<ambiente>/billing-service/health/ready`. A plataforma precisa estar ligada (workflow `platform` no `k8s-infra`).

## Fluxo de branches

- `develop`: homologação (deploy automático em `auto-shop-hml`)
- `main`: produção (deploy automático em `auto-shop-prod`)
- As duas são protegidas; toda mudança entra por Pull Request. A `main` só aceita PR vindo da `develop` (check `from develop`), com 1 aprovação. Environment `hml` só aceita `develop`; `prod` só aceita `main`.
