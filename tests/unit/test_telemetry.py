import json
import logging
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, datetime

import pytest
from newrelic import agent

from billing_service import server, telemetry
from billing_service.application.messages import Message

TRACE = {"traceparent": "00-abc-def-01"}
OLD_BODY = (
    '{"id": "1", "type": "BudgetPaid", "saga_id": "s1", "service_order_id": 7,'
    ' "occurred_at": "2026-12-07T12:00:00Z"}'
)


def _message(**changes: object) -> Message:
    return Message.model_validate_json(OLD_BODY).model_copy(update=changes)


def test_message_from_an_older_version_is_accepted() -> None:
    assert _message().trace == {}


def test_without_agent_the_message_has_no_trace() -> None:
    assert telemetry.traced(_message()).trace == {}
    with telemetry.consuming(_message()):
        assert agent.current_transaction() is None


def test_outbox_keeps_the_trace_of_the_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(telemetry, "trace_headers", lambda: TRACE)
    first = telemetry.traced(_message())
    monkeypatch.setattr(telemetry, "trace_headers", lambda: {"traceparent": "outro"})

    assert telemetry.traced(first).trace == TRACE


@pytest.mark.parametrize("trace", [TRACE, {}])
def test_consumer_joins_the_trace(monkeypatch: pytest.MonkeyPatch, trace: dict[str, str]) -> None:
    calls: list[tuple] = []
    monkeypatch.setenv("NEW_RELIC_LICENSE_KEY", "x")
    monkeypatch.setattr(agent, "application", lambda: "app")

    def task(app: str, name: str, group: str) -> nullcontext:
        calls.append((app, name, group))
        return nullcontext()

    monkeypatch.setattr(agent, "BackgroundTask", task)
    monkeypatch.setattr(
        agent,
        "accept_distributed_trace_headers",
        lambda headers, transport_type: calls.append((headers, transport_type)),
    )
    with telemetry.consuming(_message(trace=trace)):
        pass

    joined = [([("traceparent", "00-abc-def-01")], "Queue")] if trace else []
    assert calls == [("app", "BudgetPaid", "Message"), *joined]


@pytest.fixture
def restore_logging() -> Iterator[None]:
    root, uvicorn = logging.getLogger(), logging.getLogger("uvicorn")
    saved = (root.handlers[:], root.level, uvicorn.handlers[:], uvicorn.propagate)
    factory = logging.getLogRecordFactory()
    yield
    root.handlers[:], level, uvicorn.handlers[:], uvicorn.propagate = saved
    root.setLevel(level)
    logging.setLogRecordFactory(factory)


def test_json_logs_carry_the_saga(
    restore_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert server.app().title == "billing-service"
    with telemetry.consuming(_message()):
        pass
    with pytest.raises(ValueError), telemetry.consuming(_message()):
        raise ValueError
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        logging.getLogger("uvicorn.error").exception("fora")

    inside, failed, outside = (json.loads(line) for line in capsys.readouterr().err.splitlines())
    assert (inside["message"], inside["level"]) == ("Mensagem BudgetPaid processada", "INFO")
    assert (failed["message"], failed["level"]) == ("Mensagem BudgetPaid falhou", "ERROR")
    assert failed["saga_id"] == "s1"
    assert (inside["saga_id"], inside["service_order_id"]) == ("s1", 7)
    assert (inside["service"], inside["environment"]) == ("billing-service", "local")
    assert datetime.fromisoformat(inside["timestamp"]).tzinfo == UTC
    assert "saga_id" not in outside
    assert "RuntimeError: boom" in outside["exception"]


class _Ssm:
    def __init__(self, value: str | None) -> None:
        self._value = value

    def get_parameter(self, **_: object) -> dict:
        if self._value is None:
            raise ConnectionError("SSM fora do ar")
        return {"Parameter": {"Value": self._value}}


@pytest.mark.parametrize(
    ("parameter", "value", "expected"),
    [
        ("/key", "secret", ["newrelic-admin", "run-program", *server.UVICORN]),
        ("/key", None, [*server.UVICORN]),
        (None, "secret", [*server.UVICORN]),
    ],
)
def test_container_starts_with_or_without_the_key(
    monkeypatch: pytest.MonkeyPatch, parameter: str | None, value: str | None, expected: list[str]
) -> None:
    started: list[list[str]] = []
    environ = {"NEW_RELIC_LICENSE_KEY_PARAMETER": parameter} if parameter else {}
    monkeypatch.setattr(server.os, "environ", environ)
    monkeypatch.setattr(server.os, "execvp", lambda _, command: started.append(list(command)))
    monkeypatch.setattr(server.boto3, "client", lambda *_, **__: _Ssm(value))

    server.main()

    assert started == [expected]
    assert ("NEW_RELIC_LICENSE_KEY" in environ) == (expected[0] == "newrelic-admin")
