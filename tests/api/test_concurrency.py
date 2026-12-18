"""Duas requisicoes sobre o mesmo orcamento: a segunda reavalia em vez de sobrescrever."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from billing_service.adapters.dynamo.budgets_repo import DynamoBudgetRepository
from billing_service.application.budgets import BudgetService
from billing_service.application.ports import PaymentStatus
from billing_service.domain.budget import Budget
from tests.api.helpers import (
    HEADERS,
    approved_budget,
    compensate,
    create_budget,
    current,
    public_path,
    status_of,
)
from tests.conftest import FakeClock, FakeGateway


def _confirm(client: TestClient, payment_id: str) -> int:
    body = {"type": "payment", "data": {"id": payment_id}}
    return client.post("/public/webhooks/mercadopago", json=body).status_code


def test_return_and_webhook_at_the_same_time(
    client: TestClient, gateway: FakeGateway, clock: FakeClock
) -> None:
    gateway.settle("10", approved_budget(client))
    clock.race = lambda: _confirm(client, "10")

    assert _confirm(client, "10") == 200

    assert status_of(client) == "Pago"
    assert gateway.refunds == []


def test_cancel_wins_over_payment_and_money_is_returned(
    client: TestClient, gateway: FakeGateway, clock: FakeClock
) -> None:
    gateway.settle("10", approved_budget(client))
    clock.race = lambda: compensate(client, "cancel")

    assert _confirm(client, "10") == 200

    assert status_of(client) == "Cancelado"
    assert gateway.refunds == ["10"]


def test_refusal_after_payment_changes_nothing(client: TestClient, gateway: FakeGateway) -> None:
    budget = approved_budget(client)
    gateway.settle("10", budget)
    gateway.settle("11", budget, PaymentStatus.REFUSED)
    gateway.settle("12", budget, PaymentStatus.REFUNDED)

    assert [_confirm(client, payment_id) for payment_id in ("10", "11", "12")] == [200] * 3

    assert current(client)["payment_id"] == "10"
    assert status_of(client) == "Pago"


def test_double_click_keeps_the_first_checkout(
    client: TestClient, gateway: FakeGateway, clock: FakeClock
) -> None:
    budget = create_budget(client)
    path = f"{public_path(budget)}/approve"
    original = gateway.create_checkout

    def create_and_race(target: Budget, urls: object) -> str:
        gateway.create_checkout = original
        clock.race = lambda: client.post(path)
        return f"{original(target, urls)}?second"

    gateway.create_checkout = create_and_race

    response = client.post(path)

    assert response.status_code == 303
    assert response.headers["location"] == f"https://checkout.test/{budget['id']}"


def test_approve_or_reject_after_cancel(client: TestClient) -> None:
    path = public_path(create_budget(client))
    compensate(client, "cancel")

    assert client.post(f"{path}/approve").status_code == 409
    assert client.post(f"{path}/reject").status_code == 409


def test_reject_twice_and_refund_unknown_order(client: TestClient) -> None:
    path = public_path(create_budget(client))

    assert [client.post(f"{path}/reject").status_code for _ in range(2)] == [303, 303]
    assert client.post("/internal/budgets/99/refund", headers=HEADERS).status_code == 404


def test_concurrent_creation_returns_the_winner(
    table: object, client: TestClient, gateway: FakeGateway
) -> None:
    winner = create_budget(client)

    class StaleOnce(DynamoBudgetRepository):
        stale = True

        def current(self, service_order_id: int) -> Budget | None:
            if self.stale:
                self.stale = False
                return None
            return super().current(service_order_id)

    service = BudgetService(StaleOnce(table), gateway, str, lambda: datetime.now(UTC))
    lines = DynamoBudgetRepository(table).list()[0].lines

    assert service.create(1, "Outro", lines).budget.id == winner["id"]
