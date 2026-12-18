from fastapi.testclient import TestClient

from tests.conftest import BASE_URL, INTERNAL_TOKEN

HEADERS = {"X-Internal-Token": INTERNAL_TOKEN}
LINES = [
    {
        "kind": "service",
        "item_id": "s1",
        "name": "Troca de óleo",
        "quantity": 1,
        "unit_price": "120.00",
        "total": "999.00",
    },
    {"kind": "product", "item_id": "p1", "name": "Óleo", "quantity": 4, "unit_price": "43.90"},
]
TOTAL = "295.60"


def create_budget(client: TestClient, order_id: int = 1, **changes: object) -> dict:
    body = {"service_order_id": order_id, "customer_name": "Maria", "lines": LINES, **changes}
    response = client.post("/internal/budgets", json=body, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def public_path(budget: dict) -> str:
    """Caminho da pagina publica, como a app o recebe (sem a base do gateway)."""
    url = str(budget["approval_url"])
    assert url.startswith(f"{BASE_URL}/public/budgets/")
    return url.removeprefix(BASE_URL)


def approved_budget(client: TestClient, order_id: int = 1) -> dict:
    budget = create_budget(client, order_id)
    assert client.post(f"{public_path(budget)}/approve").status_code == 303
    return budget


def current(client: TestClient, order_id: int = 1) -> dict:
    response = client.get(f"/internal/budgets/{order_id}", headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def status_of(client: TestClient, order_id: int = 1) -> str:
    return str(current(client, order_id)["status"])


def compensate(client: TestClient, action: str, order_id: int = 1) -> tuple[int, str]:
    response = client.post(f"/internal/budgets/{order_id}/{action}", headers=HEADERS)
    body = response.json()
    return response.status_code, body.get("status") or body["code"]
