import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from billing_service.config import Settings
from billing_service.main import create_app
from tests.api.helpers import approved_budget, compensate, status_of
from tests.conftest import BASE_URL


@pytest.mark.parametrize(
    ("result", "status"), [("approved", "Pago"), ("refused", "Pagamento recusado")]
)
def test_simulated_checkout(table: object, settings: Settings, result: str, status: str) -> None:
    client = TestClient(create_app(settings, table=table), follow_redirects=False)
    budget = approved_budget(client)
    path = f"/public/simulator/{budget['id']}"

    assert "Simulador" in client.get(path).text
    response = client.post(f"{path}/{result}")
    assert response.status_code == 303
    client.get(response.headers["location"].removeprefix(BASE_URL))

    assert status_of(client) == status
    if result == "approved":
        assert compensate(client, "refund") == (200, "Reembolsado")


def test_simulator_ignores_foreign_payment_ids(table: object, settings: Settings) -> None:
    client = TestClient(create_app(settings, table=table))

    for payment_id in ("123", "sim-approved-x", "sim-other-x-100"):
        page = client.get("/public/payments/return", params={"payment_id": payment_id})
        assert "não concluído" in page.text


def test_simulator_only_exists_locally(table: object) -> None:
    with pytest.raises(ValidationError):
        Settings(environment="hml", payment_provider="simulator")

    client = TestClient(create_app(Settings(environment="hml", payment_provider="mercadopago")))
    assert client.get("/public/simulator/x").status_code == 404
