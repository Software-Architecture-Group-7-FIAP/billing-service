"""Unico ponto de contato com o New Relic. Sem o agente (local, testes, chave ausente), nada e
enviado e o servico funciona igual."""

import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType

from newrelic import agent

from billing_service.application.messages import Message

logger = logging.getLogger(__name__)

# Vai em todo log emitido durante o consumo da mensagem.
log_context: ContextVar[Mapping[str, str | int]] = ContextVar(
    "log_context", default=MappingProxyType({})
)


def _ids(message: Message) -> dict[str, str | int]:
    ids = {"saga_id": message.saga_id, "service_order_id": message.service_order_id}
    return {name: value for name, value in ids.items() if value is not None}


def trace_headers() -> dict[str, str]:
    headers: list[tuple[str, str]] = []
    agent.insert_distributed_trace_headers(headers)
    return dict(headers)


def traced(message: Message) -> Message:
    """O agente nao propaga o trace por SQS/SNS, e o outbox envia depois, fora da transacao que
    gerou a mensagem. Por isso o trace viaja dentro dela."""
    if message.trace:
        return message
    agent.add_custom_attributes(list(_ids(message).items()))
    return message.model_copy(update={"trace": trace_headers()})


@contextmanager
def _logged(message: Message) -> Iterator[None]:
    """Dentro da transacao, para o log abrir a partir do trace."""
    try:
        yield
    except Exception:
        logger.error("Mensagem %s falhou", message.type)  # o traceback sai em run_forever
        raise
    logger.info("Mensagem %s processada", message.type)


@contextmanager
def consuming(message: Message) -> Iterator[None]:
    """Uma transacao por mensagem, no trace de quem a enviou."""
    ids = _ids(message)
    token = log_context.set(ids)
    try:
        if "NEW_RELIC_LICENSE_KEY" not in os.environ:
            with _logged(message):
                yield
            return
        with agent.BackgroundTask(agent.application(), name=message.type, group="Message"):
            if message.trace:
                headers = list(message.trace.items())
                agent.accept_distributed_trace_headers(headers, transport_type="Queue")
            agent.add_custom_attributes(list(ids.items()))
            with _logged(message):
                yield
    finally:
        log_context.reset(token)


def ignore() -> None:
    """Probes do Kubernetes nao entram nas metricas."""
    agent.ignore_transaction()
