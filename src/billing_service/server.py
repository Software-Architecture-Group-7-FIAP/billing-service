"""Entrada do container: `python -m billing_service.server`.

Le a license key do New Relic no SSM e troca este processo pelo uvicorn, para o agente carregar
antes do FastAPI e o pod continuar recebendo o sinal de parada."""

import json
import logging
import os
from datetime import UTC, datetime

import boto3
from botocore.config import Config
from fastapi import FastAPI
from newrelic import agent

from billing_service import telemetry

logger = logging.getLogger(__name__)

# Sem access log: o caminho publico do orcamento tem um token.
UVICORN: tuple[str, ...] = (
    "uvicorn",
    "--factory",
    "billing_service.server:app",
    "--host",
    "0.0.0.0",  # nosec B104 - dentro do container
    "--port",
    "8000",
    "--no-access-log",
)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "service": "billing-service",
            "environment": os.environ.get("BILL_ENVIRONMENT", "local"),
            "trace.id": agent.current_trace_id(),
            **telemetry.log_context.get(),
        }
        error = {"exception": self.formatException(record.exc_info)} if record.exc_info else {}
        return json.dumps({**data, **error}, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    for name in ("httpx", "botocore", "boto3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    uvicorn = logging.getLogger("uvicorn")
    uvicorn.handlers.clear()
    uvicorn.propagate = True
    factory = logging.getLogRecordFactory()

    def with_context(*args: object, **kwargs: object) -> logging.LogRecord:
        record = factory(*args, **kwargs)
        record.__dict__.update(telemetry.log_context.get())
        return record

    logging.setLogRecordFactory(with_context)


def app() -> FastAPI:
    configure_logging()
    from billing_service.main import app as application

    return application


def _license_key(parameter: str) -> str | None:
    config = Config(connect_timeout=3, read_timeout=5, retries={"total_max_attempts": 2})
    region = os.environ.get("AWS_REGION", "us-east-1")
    try:
        ssm = boto3.client("ssm", region_name=region, config=config)
        response = ssm.get_parameter(Name=parameter, WithDecryption=True)
    except Exception:  # observabilidade nao pode impedir o servico de subir
        logger.exception("License key do New Relic indisponivel; subindo sem o agente")
        return None
    return str(response["Parameter"]["Value"])


def main() -> None:
    parameter = os.environ.get("NEW_RELIC_LICENSE_KEY_PARAMETER")
    key = _license_key(parameter) if parameter else None
    command = UVICORN
    if key:
        os.environ["NEW_RELIC_LICENSE_KEY"] = key
        command = ("newrelic-admin", "run-program", *UVICORN)
    os.execvp(command[0], command)  # nosec B606 - comando fixo, sem shell


if __name__ == "__main__":
    main()
