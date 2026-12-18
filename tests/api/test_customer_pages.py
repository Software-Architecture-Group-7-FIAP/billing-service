from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from billing_service.application.ports import PaymentStatus
from billing_service.config import Settings
from billing_service.main import create_app
from tests.api.helpers import compensate, create_budget, public_path
from tests.conftest import FakeGateway

PRICE = "R$ 295,60"
SITE = "https://app.test"
FOLLOW = f'href="{SITE}/acompanhar"'


def _approve(client: TestClient, budget: dict) -> None:
    assert client.post(f"{public_path(budget)}/approve").status_code == 303


def _reject(client: TestClient, budget: dict, _: FakeGateway) -> None:
    assert client.post(f"{public_path(budget)}/reject").status_code == 303


def _pay(client: TestClient, budget: dict, gateway: FakeGateway) -> None:
    _approve(client, budget)
    gateway.settle("10", budget)
    client.get("/public/payments/return?payment_id=10")


def _refuse(client: TestClient, budget: dict, gateway: FakeGateway) -> None:
    _approve(client, budget)
    gateway.settle("10", budget, PaymentStatus.REFUSED)
    client.get("/public/payments/return?payment_id=10")


def _refund(client: TestClient, budget: dict, gateway: FakeGateway) -> None:
    _pay(client, budget, gateway)
    assert compensate(client, "refund")[0] == 200


def _cancel(client: TestClient, budget: dict, _: FakeGateway) -> None:
    assert compensate(client, "cancel")[0] == 200


def test_should_open_with_the_price_when_the_budget_waits_for_approval(client: TestClient) -> None:
    page = client.get(public_path(create_budget(client, customer_name="Joana Lima"))).text

    assert f"<h1>Joana, o conserto fica em {PRICE}</h1>" in page
    assert "4x Óleo" in page
    assert "<span>Troca de óleo</span>" in page
    assert "Aprovar e pagar" in page
    assert "Recusar orçamento" in page


def test_should_ask_only_for_the_payment_when_already_approved(client: TestClient) -> None:
    budget = create_budget(client)
    _approve(client, budget)

    page = client.get(public_path(budget)).text

    assert f"<h1>Maria, falta pagar {PRICE}</h1>" in page
    assert "Recusar orçamento" not in page


@pytest.mark.parametrize(
    ("act", "heading"),
    [
        (_reject, "Você recusou este orçamento"),
        (_pay, "Pago. Agora é com a oficina."),
        (_refuse, "O pagamento não foi aprovado"),
        (_refund, f"Devolvemos {PRICE}"),
        (_cancel, "Este orçamento foi cancelado"),
    ],
)
def test_should_offer_no_action_when_the_budget_is_settled(
    client: TestClient,
    gateway: FakeGateway,
    act: Callable[[TestClient, dict, FakeGateway], None],
    heading: str,
) -> None:
    budget = create_budget(client)
    act(client, budget, gateway)

    page = client.get(public_path(budget)).text

    assert f"<h1>{heading}</h1>" in page
    assert "<form" not in page


def test_should_link_to_the_tracking_page_only_when_paid(
    table: object, settings: Settings, gateway: FakeGateway
) -> None:
    app = create_app(settings.model_copy(update={"site_url": SITE}), table=table, gateway=gateway)
    client = TestClient(app, follow_redirects=False)
    budget = create_budget(client)
    assert FOLLOW not in client.get(public_path(budget)).text
    _pay(client, budget, gateway)

    returned = client.get("/public/payments/return?payment_id=10").text

    assert FOLLOW in returned
    assert FOLLOW in client.get(public_path(budget)).text
    # O id do pagamento pode ser adivinhado: o retorno nao mostra valor, nome nem OS.
    assert "295,60" not in returned
    assert "Maria" not in returned


def test_should_show_no_tracking_link_when_the_site_is_unknown(
    client: TestClient, gateway: FakeGateway
) -> None:
    budget = create_budget(client)
    _pay(client, budget, gateway)

    assert "/acompanhar" not in client.get(public_path(budget)).text
