# billing-service

Microsserviço de **Orçamento e Pagamento** do sistema da oficina mecânica (Tech Challenge SOAT, Fase 4).

Responsabilidades planejadas: geração e envio de orçamentos para aprovação, registro e verificação de pagamentos (integração com Mercado Pago) e atualização do status da OS após o pagamento.

> Status: **esqueleto** (Etapa 1). Por enquanto só expõe os endpoints de health. O domínio entra na Etapa 5.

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
| `uv run poe check` | lint + formatação + testes |

## Imagem Docker

```bash
docker build -t billing-service:local .
docker run --rm -p 8000:8000 billing-service:local
```

Imagem multi-stage, roda com usuário não-root (UID 10001) e tem healthcheck em `/health/live`.

## Endpoints

| Método | Caminho | Descrição |
|---|---|---|
| GET | `/health/live` | Liveness |
| GET | `/health/ready` | Readiness |
| GET | `/docs` | Swagger UI |

## Fluxo de branches

- `develop`: homologação (deploy automático, a partir da Etapa 4)
- `main`: produção (deploy automático, a partir da Etapa 4)
- As duas são protegidas; toda mudança entra por Pull Request.
