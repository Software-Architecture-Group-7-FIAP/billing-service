from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from billing_service.application.ports import PaymentStatus
from tests.api.helpers import approved_budget, compensate, create_budget, current, status_of
from tests.conftest import FakeGateway


def _return(client: TestClient, payment_id: str) -> str:
    response = client.get("/public/payments/return", params={"payment_id": payment_id})
    assert response.status_code == 200, response.text
    return response.text


def _webhook(client: TestClient, payment_id: object) -> int:
    body = {"type": "payment", "action": "payment.updated", "data": {"id": payment_id}}
    return client.post("/public/webhooks/mercadopago", json=body).status_code


def test_return_and_webhook_confirm_the_same_payment_once(
    client: TestClient, gateway: FakeGateway
) -> None:
    gateway.settle("10", approved_budget(client))

    assert "Pagamento confirmado" in _return(client, "10")
    assert _webhook(client, 10) == 200

    budget = current(client)
    assert (budget["status"], budget["payment_id"]) == ("Pago", "10")
    assert gateway.refunds == []
    assert create_budget(client)["id"] == budget["id"]


def test_refused_payment(client: TestClient, gateway: FakeGateway) -> None:
    gateway.settle("10", approved_budget(client), PaymentStatus.REFUSED)

    assert "Pagamento recusado" in _return(client, "10")
    assert status_of(client) == "Pagamento recusado"


def test_pending_payment_changes_nothing(client: TestClient, gateway: FakeGateway) -> None:
    gateway.settle("10", approved_budget(client), PaymentStatus.PENDING)

    assert "em processamento" in _return(client, "10")
    assert status_of(client) == "Aguardando pagamento"


@pytest.mark.parametrize("payment_id", ["", "null", "999"])
def test_return_without_known_payment(client: TestClient, payment_id: str) -> None:
    approved_budget(client)

    assert "não concluído" in _return(client, payment_id)
    assert status_of(client) == "Aguardando pagamento"


def test_payment_for_another_budget_is_ignored(client: TestClient, gateway: FakeGateway) -> None:
    budget = approved_budget(client)
    gateway.settle("11", budget, external_reference="other")

    assert _webhook(client, "11") == 200
    assert status_of(client) == "Aguardando pagamento"
    assert gateway.refunds == []


@pytest.mark.parametrize("changes", [{"amount": Decimal("1.00")}, {"currency": "USD"}])
def test_approved_payment_with_wrong_amount_or_currency_is_refunded(
    client: TestClient, gateway: FakeGateway, changes: dict[str, object]
) -> None:
    gateway.settle("10", approved_budget(client), **changes)

    assert "devolvido" in _return(client, "10")
    assert status_of(client) == "Aguardando pagamento"
    assert gateway.refunds == ["10"]


def test_pending_payment_with_wrong_amount_is_ignored(
    client: TestClient, gateway: FakeGateway
) -> None:
    gateway.settle("10", approved_budget(client), PaymentStatus.PENDING, amount=Decimal("1.00"))

    assert "não concluído" in _return(client, "10")
    assert status_of(client) == "Aguardando pagamento"
    assert gateway.refunds == []


def test_payment_after_cancel_or_second_payment_is_refunded(
    client: TestClient, gateway: FakeGateway
) -> None:
    cancelled = approved_budget(client, 1)
    compensate(client, "cancel", 1)
    gateway.settle("10", cancelled)
    assert "devolvido" in _return(client, "10")
    assert status_of(client, 1) == "Cancelado"

    paid = approved_budget(client, 2)
    gateway.settle("20", paid)
    gateway.settle("21", paid)
    _webhook(client, "20")
    _webhook(client, "21")

    assert gateway.refunds == ["10", "21"]
    assert current(client, 2)["payment_id"] == "20"


def test_refund_is_idempotent(client: TestClient, gateway: FakeGateway) -> None:
    budget = approved_budget(client)
    assert compensate(client, "refund") == (409, "conflict")
    gateway.settle("10", budget)
    _webhook(client, "10")

    assert [compensate(client, "refund") for _ in range(2)] == [(200, "Reembolsado")] * 2
    assert gateway.refunds == ["10"]
    assert compensate(client, "cancel") == (200, "Reembolsado")


def test_refund_already_made_at_the_provider(client: TestClient, gateway: FakeGateway) -> None:
    budget = approved_budget(client)
    gateway.settle("10", budget)
    _webhook(client, "10")
    gateway.settle("10", budget, PaymentStatus.REFUNDED)

    assert compensate(client, "refund") == (200, "Reembolsado")
    assert gateway.refunds == []


def test_refund_failure_keeps_budget_paid(client: TestClient, gateway: FakeGateway) -> None:
    gateway.settle("10", approved_budget(client))
    _webhook(client, "10")
    gateway.down = True

    assert compensate(client, "refund") == (502, "payment_gateway_error")
    assert status_of(client) == "Pago"


def test_webhook_ignores_noise_and_asks_retry_when_provider_is_down(
    client: TestClient, gateway: FakeGateway
) -> None:
    url = "/public/webhooks/mercadopago"
    for content in (b"", b"not json", b"[]", b'{"type":"plan","data":{"id":"1"}}', b'{"data":1}'):
        assert client.post(url, content=content).status_code == 200
    assert _webhook(client, "999") == 200

    gateway.down = True
    assert _webhook(client, "10") == 502
