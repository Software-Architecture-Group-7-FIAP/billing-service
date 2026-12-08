from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from billing_service.application.ports import PaymentStatus
from tests.api.helpers import (
    HEADERS,
    LINES,
    TOTAL,
    approved_budget,
    compensate,
    create_budget,
    current,
    public_path,
    status_of,
)
from tests.conftest import FakeClock, FakeGateway


def test_create_recomputes_total_and_is_idempotent(client: TestClient) -> None:
    first = create_budget(client)
    second = create_budget(client, customer_name="Outro")

    assert (first["status"], first["total"]) == ("Aguardando aprovação", TOTAL)
    assert (second["id"], second["customer_name"]) == (first["id"], "Maria")
    # O token so existe como hash: a repeticao emite outro link, e os dois valem.
    assert second["approval_url"] != first["approval_url"]
    for budget in (first, second):
        assert client.get(public_path(budget)).status_code == 200


@pytest.mark.parametrize(
    "changes",
    [
        {"lines": []},
        {"lines": [{**LINES[0], "quantity": 0}]},
        {"lines": [{**LINES[0], "unit_price": "-1"}]},
        {"service_order_id": 0},
        {"customer_name": "  "},
    ],
)
def test_create_rejects_invalid_input(client: TestClient, changes: dict) -> None:
    body = {"service_order_id": 1, "customer_name": "Maria", "lines": LINES, **changes}

    assert client.post("/internal/budgets", json=body, headers=HEADERS).status_code == 422


def test_rejected_budget_allows_a_new_one_for_the_same_order(client: TestClient) -> None:
    first = create_budget(client)
    assert client.post(f"{public_path(first)}/reject").status_code == 303
    assert status_of(client) == "Recusado"
    assert compensate(client, "cancel") == (200, "Recusado")

    second = create_budget(client)

    assert second["id"] != first["id"]
    assert current(client)["id"] == second["id"]


def test_approve_creates_one_checkout_and_redirects(
    client: TestClient, gateway: FakeGateway
) -> None:
    budget = create_budget(client)
    path = public_path(budget)

    responses = [client.post(f"{path}/approve") for _ in range(2)]

    assert [r.headers["location"] for r in responses] == [
        f"https://checkout.test/{budget['id']}"
    ] * 2
    assert len(gateway.checkouts) == 1
    assert gateway.checkouts[0][1].webhook.endswith("/public/webhooks/mercadopago")
    assert status_of(client) == "Aguardando pagamento"
    assert "Continuar para o pagamento" in client.get(path).text
    assert client.post(f"{path}/reject").status_code == 409


def test_approve_with_gateway_down_keeps_budget_pending(
    client: TestClient, gateway: FakeGateway
) -> None:
    budget = create_budget(client)
    gateway.down = True

    response = client.post(f"{public_path(budget)}/approve")

    assert response.status_code == 502
    assert response.headers["content-type"].startswith("text/html")
    assert status_of(client) == "Aguardando aprovação"


def test_page_escapes_content_and_expires(client: TestClient, clock: FakeClock) -> None:
    budget = create_budget(client, customer_name="<script>alert(1)</script>")
    path = public_path(budget)

    page = client.get(path)

    assert "<script>" not in page.text
    assert "R$\u00a0295,60" in page.text
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"

    clock.advance(timedelta(days=7))
    assert client.get(path).status_code == 404
    assert client.post(f"{path}/approve").status_code == 404
    renewed = create_budget(client)
    assert renewed["id"] == budget["id"]
    assert client.get(public_path(renewed)).status_code == 200


def test_unknown_link_returns_html_404(client: TestClient) -> None:
    response = client.get("/public/budgets/nope")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("text/html")


def test_cancel_is_idempotent_and_blocked_when_paid(
    client: TestClient, gateway: FakeGateway
) -> None:
    create_budget(client, 1)
    assert [compensate(client, "cancel") for _ in range(2)] == [(200, "Cancelado")] * 2

    paid = approved_budget(client, 2)
    gateway.settle("10", paid)
    client.get("/public/payments/return", params={"payment_id": "10"})
    assert compensate(client, "cancel", 2) == (409, "conflict")

    refused = approved_budget(client, 3)
    gateway.settle("11", refused, PaymentStatus.REFUSED)
    client.get("/public/payments/return", params={"payment_id": "11"})
    assert compensate(client, "cancel", 3) == (200, "Cancelado")


def test_admin_lists_newest_first_and_reads_one(client: TestClient, auth: dict[str, str]) -> None:
    first, second = create_budget(client, 1), create_budget(client, 2)

    listed = client.get("/budgets", headers=auth).json()

    assert [b["id"] for b in listed] == [second["id"], first["id"]]
    assert client.get(f"/budgets/{first['id']}", headers=auth).json()["total"] == TOTAL
    assert client.get("/budgets/unknown", headers=auth).status_code == 404


def test_requires_credentials(client: TestClient) -> None:
    assert client.get("/budgets").status_code == 401
    assert client.get("/budgets", headers={"Authorization": "Bearer x"}).status_code == 401
    assert client.get("/internal/budgets/1").status_code == 401
    wrong = {"X-Internal-Token": "wrong"}
    assert client.post("/internal/budgets/1/refund", headers=wrong).status_code == 401
    assert client.get("/internal/budgets/1", headers=HEADERS).status_code == 404
