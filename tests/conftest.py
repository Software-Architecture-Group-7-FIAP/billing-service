from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import boto3
import jwt
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws
from pydantic import SecretStr

from billing_service.application.ports import CheckoutUrls, Payment, PaymentStatus
from billing_service.bootstrap import create_table
from billing_service.config import Settings
from billing_service.domain.budget import Budget
from billing_service.domain.exceptions import PaymentGatewayError
from billing_service.main import create_app

JWT_SECRET = "jwt-secret-for-tests-0123456789abcdef"
INTERNAL_TOKEN = "internal-token-for-tests-0123456789"
TABLE = "auto-shop-billing-test"
BASE_URL = "https://gateway.test/hml/billing-service"


@dataclass
class FakeClock:
    """O relogio e lido entre a leitura e a gravacao: `race` simula outra requisicao no meio."""

    now: datetime = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    race: Callable[[], object] | None = None

    def __call__(self) -> datetime:
        race, self.race = self.race, None
        if race is not None:
            race()
        self.now = self.now + timedelta(seconds=1)
        return self.now

    def advance(self, delta: timedelta) -> None:
        self.now = self.now + delta


@dataclass
class FakeGateway:
    """Provedor de pagamento em memoria: o teste decide o que o provedor responde."""

    payments: dict[str, Payment] = field(default_factory=dict)
    checkouts: list[tuple[Budget, CheckoutUrls]] = field(default_factory=list)
    refunds: list[str] = field(default_factory=list)
    down: bool = False

    def _check(self) -> None:
        if self.down:
            raise PaymentGatewayError("Provedor de pagamento indisponível")

    def create_checkout(self, budget: Budget, urls: CheckoutUrls) -> str:
        self._check()
        self.checkouts = [*self.checkouts, (budget, urls)]
        return f"https://checkout.test/{budget.id}"

    def get_payment(self, payment_id: str) -> Payment | None:
        self._check()
        return self.payments.get(payment_id)

    def refund(self, payment_id: str) -> None:
        self._check()
        self.refunds = [*self.refunds, payment_id]

    def settle(
        self,
        payment_id: str,
        budget: dict,
        status: PaymentStatus = PaymentStatus.APPROVED,
        **changes: object,
    ) -> None:
        payment = Payment(payment_id, status, str(budget["id"]), Budget.money(budget["total"]))
        self.payments = {**self.payments, payment_id: replace(payment, **changes)}


@pytest.fixture
def table(monkeypatch: pytest.MonkeyPatch) -> Iterator[object]:
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    with mock_aws():
        resource = boto3.resource("dynamodb", region_name="us-east-1")
        create_table(resource, TABLE)
        yield resource.Table(TABLE)


@pytest.fixture
def settings() -> Settings:
    return Settings(
        table_name=TABLE,
        public_base_url=BASE_URL,
        jwt_secret=SecretStr(JWT_SECRET),
        internal_token=SecretStr(INTERNAL_TOKEN),
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def client(table: object, settings: Settings, gateway: FakeGateway, clock: FakeClock) -> TestClient:
    app = create_app(settings, table=table, gateway=gateway, clock=clock)
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def auth() -> dict[str, str]:
    now = datetime.now(UTC)
    claims = {
        "sub": "admin",
        "iss": "os-service",
        "aud": "gateway",
        "iat": now,
        "exp": now + timedelta(minutes=5),
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, JWT_SECRET, algorithm='HS256')}"}


@pytest.fixture
def internal() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_TOKEN}
