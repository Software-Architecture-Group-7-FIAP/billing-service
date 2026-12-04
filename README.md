# billing-service

Microsserviço de **Orçamento e Pagamento** do sistema da oficina mecânica (Tech Challenge SOAT, Fase 4).

Responsabilidades planejadas: geração e envio de orçamentos para aprovação, registro e verificação de pagamentos (integração com Mercado Pago) e atualização do status da OS após o pagamento.

> Status: **esqueleto** (Etapas 1 a 4). Por enquanto só expõe os endpoints de health; já tem CI/CD com deploy automático em hml e prod. O domínio entra na Etapa 5.

## Stack

| Item | Escolha |
|---|---|
| Linguagem | Python 3.12 |
| Framework | FastAPI + Uvicorn |
| Ambiente e dependências | [uv](https://docs.astral.sh/uv/) (`uv.lock`) |
| Tarefas | [poethepoet](https://poethepoet.natn.io/): os mesmos comandos rodam local e na CI |
| Qualidade | ruff, pytest + pytest-cov (gate de 80%) |
| Banco (planejado) | Amazon DynamoDB |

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
| `uv run poe check` | lint + formatação + testes + manifests |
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
  overlays/local/       namespace auto-shop-local, imagem billing-service:local (k3d), ingress /local/billing-service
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

## Endpoints

| Método | Caminho | Descrição |
|---|---|---|
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Readiness |
| GET | `/docs` | Swagger UI |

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
