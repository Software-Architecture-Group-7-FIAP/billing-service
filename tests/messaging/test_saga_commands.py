"""Comandos da saga, eventos das decisoes do cliente e transporte (moto)."""

import time
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from billing_service.adapters.messaging import run_forever
from billing_service.application.messages import Message
from billing_service.application.ports import PaymentStatus
from billing_service.config import Settings
from billing_service.domain.exceptions import ConflictError, PaymentGatewayError, ValidationError
from billing_service.main import create_app
from billing_service.runtime import Runtime
from tests.api.helpers import LINES, TOTAL, approved_budget, create_budget, current, public_path
from tests.conftest import FakeClock, FakeGateway
from tests.messaging.broker import Broker

SAGA = "saga-1"


def _command(
    kind: str, saga_id: str | None = SAGA, order: int | None = 7, **data: object
) -> Message:
    return Message(
        id=str(uuid4()),
        type=kind,
        saga_id=saga_id,
        service_order_id=order,
        occurred_at=datetime.now(UTC),
        data=data,
    )


def _create(saga_id: str = SAGA) -> Message:
    return _command("CreateBudget", saga_id, customer_name="Maria", lines=LINES)


@pytest.fixture
def broker(table: object) -> Broker:
    return Broker()


@pytest.fixture
def runtime(client: TestClient, broker: Broker) -> Runtime:
    runtime: Runtime = client.app.state.runtime  # type: ignore[attr-defined]
    runtime.settings = runtime.settings.model_copy(
        update={"queue_name": "commands.fifo", "events_topic_arn": broker.topic}
    )
    return runtime


def _handle(runtime: Runtime, command: Message) -> Message:
    reply = runtime.commands.handle(command)
    assert reply is not None
    return reply


def _issue(runtime: Runtime, saga_id: str = SAGA) -> dict:
    """Cria pelo comando e devolve no formato dos helpers da API."""
    return _handle(runtime, _create(saga_id)).data


def _approve(client: TestClient, issued: dict) -> dict:
    assert client.post(f"{public_path(issued)}/approve").status_code == 303
    return current(client, 7)


def _confirm(client: TestClient, payment_id: str) -> None:
    body = {"type": "payment", "data": {"id": payment_id}}
    assert client.post("/public/webhooks/mercadopago", json=body).status_code == 200


def _pending(runtime: Runtime) -> list[str]:
    return [message.type for message in runtime.outbox.pending()]


def test_create_replies_with_link_and_total(client: TestClient, runtime: Runtime) -> None:
    command = _create()

    first, second = _handle(runtime, command), _handle(runtime, command)

    assert (first.type, first.saga_id, first.service_order_id) == ("BudgetCreated", SAGA, 7)
    assert first.data["total"] == TOTAL
    assert first.id == second.id
    assert client.get(public_path(first.data)).status_code == 200
    assert len(runtime.budgets.list()) == 1


def test_repeated_create_never_reopens_a_closed_budget(
    client: TestClient, runtime: Runtime
) -> None:
    command = _create()
    issued = _handle(runtime, command).data
    client.post(f"{public_path(issued)}/reject")

    _handle(runtime, command)

    assert current(client, 7)["status"] == "Recusado"
    _handle(runtime, _create("saga-2"))
    assert current(client, 7)["status"] == "Aguardando aprovação"
    assert len(runtime.budgets.list()) == 2


def test_open_budget_of_another_saga_is_a_conflict(client: TestClient, runtime: Runtime) -> None:
    create_budget(client, 7)

    with pytest.raises(ConflictError):
        runtime.commands.handle(_create())


def test_customer_decisions_become_events(
    client: TestClient, runtime: Runtime, gateway: FakeGateway, broker: Broker
) -> None:
    budget = _approve(client, _issue(runtime))
    gateway.settle("10", budget)
    _confirm(client, "10")
    _confirm(client, "10")
    assert broker.published() == []  # ainda so no outbox, como numa queda antes de publicar

    runtime.relay.flush()

    events = broker.published()
    assert [(e["type"], e["saga_id"], e["service_order_id"]) for e in events] == [
        ("BudgetApproved", SAGA, 7),
        ("BudgetPaid", SAGA, 7),
    ]
    assert runtime.outbox.pending() == []


def test_rejection_and_refused_payment_become_events(
    client: TestClient, runtime: Runtime, gateway: FakeGateway
) -> None:
    client.post(f"{public_path(_issue(runtime))}/reject")
    budget = _approve(client, _issue(runtime, "saga-2"))
    gateway.settle("10", budget, PaymentStatus.REFUSED)
    _confirm(client, "10")

    assert _pending(runtime) == ["BudgetRejected", "BudgetApproved", "PaymentRefused"]


def test_budget_outside_saga_has_no_events(client: TestClient, runtime: Runtime) -> None:
    approved_budget(client)

    assert _pending(runtime) == []


def test_close_cancels_unpaid_budget(
    client: TestClient, runtime: Runtime, gateway: FakeGateway
) -> None:
    _approve(client, _issue(runtime))
    command = _command("CloseBudget")

    replies = [_handle(runtime, command) for _ in range(2)]

    assert {(r.type, r.data["budget_status"]) for r in replies} == {("BudgetClosed", "Cancelado")}
    assert gateway.refunds == []


def test_close_cancels_after_refused_payment(
    client: TestClient, runtime: Runtime, gateway: FakeGateway
) -> None:
    gateway.settle("10", _approve(client, _issue(runtime)), PaymentStatus.REFUSED)
    _confirm(client, "10")

    assert _handle(runtime, _command("CloseBudget")).data == {"budget_status": "Cancelado"}


def test_close_refunds_paid_budget_once(
    client: TestClient, runtime: Runtime, gateway: FakeGateway
) -> None:
    gateway.settle("10", _approve(client, _issue(runtime)))
    _confirm(client, "10")
    command = _command("CloseBudget")

    replies = [_handle(runtime, command) for _ in range(2)]

    assert [r.data["budget_status"] for r in replies] == ["Reembolsado"] * 2
    assert gateway.refunds == ["10"]


def test_close_refunds_payment_that_arrives_meanwhile(
    client: TestClient, runtime: Runtime, gateway: FakeGateway, clock: FakeClock
) -> None:
    gateway.settle("10", _approve(client, _issue(runtime)))
    clock.race = lambda: _confirm(client, "10")

    assert _handle(runtime, _command("CloseBudget")).data == {"budget_status": "Reembolsado"}
    assert gateway.refunds == ["10"]


def test_failed_refund_keeps_command_and_budget(
    client: TestClient, runtime: Runtime, gateway: FakeGateway, broker: Broker
) -> None:
    gateway.settle("10", _approve(client, _issue(runtime)))
    _confirm(client, "10")
    broker.send(_command("CloseBudget").model_dump_json())
    gateway.down = True

    with pytest.raises(PaymentGatewayError):
        runtime.worker.poll(wait_seconds=0)
    assert (broker.waiting(), current(client, 7)["status"]) == (1, "Pago")

    gateway.down = False
    runtime.worker.poll(wait_seconds=0)
    assert (broker.waiting(), current(client, 7)["status"]) == (0, "Reembolsado")
    assert [event["type"] for event in broker.published()] == ["BudgetClosed"]


def test_close_ignores_budget_of_another_saga(client: TestClient, runtime: Runtime) -> None:
    assert _handle(runtime, _command("CloseBudget")).data == {"budget_status": None}
    _issue(runtime)

    reply = _handle(runtime, _command("CloseBudget", "saga-2"))

    assert reply.data == {"budget_status": None}
    assert current(client, 7)["status"] == "Aguardando aprovação"


@pytest.mark.parametrize("command", [_command("Unknown"), _command("CloseBudget", order=None)])
def test_invalid_command_raises(runtime: Runtime, command: Message) -> None:
    with pytest.raises(ValidationError):
        runtime.commands.handle(command)


def test_loop_survives_errors() -> None:
    stop, calls = Event(), []

    def step() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        stop.set()

    run_forever("test", step, stop, backoff=0)

    assert len(calls) == 2


def test_shutdown_waits_for_the_consumer(
    table: object, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    finished = []

    def slow(name: str, step: object, stop: Event) -> None:
        stop.wait()
        time.sleep(0.2)
        finished.append(name)

    monkeypatch.setattr("billing_service.runtime.run_forever", slow)
    with TestClient(
        create_app(settings.model_copy(update={"queue_name": "commands.fifo"}), table=table)
    ):
        assert finished == []

    assert "consumidor" in finished


def test_app_consumes_in_background(
    broker: Broker,
    table: object,
    settings: Settings,
    gateway: FakeGateway,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("billing_service.main.SHUTDOWN_SECONDS", 0)  # o long poll do moto dura 20 s
    update = {"queue_name": "commands.fifo", "events_topic_arn": broker.topic}
    broker.send(_create().model_dump_json())

    with TestClient(create_app(settings.model_copy(update=update), table, gateway)):
        for _ in range(100):
            if events := broker.published():
                break
            Event().wait(0.05)

    assert [event["type"] for event in events] == ["BudgetCreated"]
