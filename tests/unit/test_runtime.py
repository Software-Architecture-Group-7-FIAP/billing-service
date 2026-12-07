import boto3
import pytest
from moto import mock_aws

from billing_service.adapters.payments.mercadopago import MercadoPagoGateway
from billing_service.config import Settings, ssm_value
from billing_service.domain.exceptions import PaymentGatewayError
from billing_service.runtime import Runtime

TOKEN = "/auto-shop/billing-service/hml/mp-access-token"
GATEWAY = "/auto-shop/platform/gateway-url"


@pytest.fixture
def ssm(monkeypatch: pytest.MonkeyPatch):
    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(name, "testing")
    ssm_value.cache_clear()
    with mock_aws():
        yield boto3.client("ssm", region_name="us-east-1")
    ssm_value.cache_clear()


def _runtime() -> Runtime:
    return Runtime(
        Settings(
            environment="hml",
            payment_provider="mercadopago",
            public_base_path="/hml/billing-service",
            gateway_url_parameter=GATEWAY,
            mp_access_token_parameter=TOKEN,
        )
    )


def test_public_url_comes_from_the_platform_contract(ssm) -> None:
    ssm.put_parameter(Name=GATEWAY, Value="https://gw.test", Type="String")

    assert _runtime().public_url("/public/x") == "https://gw.test/hml/billing-service/public/x"


def test_placeholder_credential_fails_until_replaced_without_restart(ssm) -> None:
    runtime = _runtime()
    assert isinstance(runtime.gateway, MercadoPagoGateway)
    ssm.put_parameter(Name=TOKEN, Value="PLACEHOLDER", Type="SecureString")
    with pytest.raises(PaymentGatewayError):
        runtime.mp_access_token()

    ssm.put_parameter(Name=TOKEN, Value="real", Type="SecureString", Overwrite=True)

    assert runtime.mp_access_token() == "real"


def test_missing_configuration() -> None:
    with pytest.raises(RuntimeError):
        Runtime(Settings()).internal_token()
