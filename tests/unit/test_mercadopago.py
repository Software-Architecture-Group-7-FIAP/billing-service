import json
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from billing_service.adapters.payments.mercadopago import MercadoPagoGateway
from billing_service.application.ports import CheckoutUrls, Payment, PaymentStatus
from billing_service.domain.budget import Budget, BudgetLine
from billing_service.domain.exceptions import PaymentGatewayError

BUDGET = Budget.create(
    7, "Maria", [BudgetLine("product", "p1", "Óleo", 4, Decimal("43.90"))], datetime.now(UTC)
)
URLS = CheckoutUrls(result="https://gw/return", webhook="https://gw/webhook")
Handler = Callable[[httpx.Request], httpx.Response]


def _gateway(handler: Handler, sandbox: bool = False) -> MercadoPagoGateway:
    return MercadoPagoGateway(lambda: "token", sandbox, httpx.MockTransport(handler))


@pytest.mark.parametrize(("sandbox", "expected"), [(False, "https://live"), (True, "https://test")])
def test_create_checkout(sandbox: bool, expected: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("POST", "/checkout/preferences")
        assert request.headers["authorization"] == "Bearer token"
        body = json.loads(request.content)
        assert body["external_reference"] == BUDGET.id
        assert body["items"][0] == {
            "id": "p1",
            "title": "Óleo",
            "quantity": 4,
            "unit_price": 43.9,
            "currency_id": "BRL",
        }
        assert set(body["back_urls"].values()) == {URLS.result}
        assert body["notification_url"] == URLS.webhook
        return httpx.Response(
            201, json={"init_point": "https://live", "sandbox_init_point": "https://test"}
        )

    assert _gateway(handler, sandbox).create_checkout(BUDGET, URLS) == expected


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        ("approved", PaymentStatus.APPROVED),
        ("rejected", PaymentStatus.REFUSED),
        ("cancelled", PaymentStatus.PENDING),  # Pix ou boleto expirado: o link continua valendo
        ("in_process", PaymentStatus.PENDING),
        ("refunded", PaymentStatus.REFUNDED),
    ],
)
def test_get_payment_maps_status(raw: str, status: PaymentStatus) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/payments/10"
        return httpx.Response(
            200,
            json={
                "status": raw,
                "external_reference": "b1",
                "transaction_amount": 24.5,
                "currency_id": "USD",
            },
        )

    expected = Payment("10", status, "b1", Decimal("24.50"), "USD")
    assert _gateway(handler).get_payment("10") == expected


def test_unknown_or_malformed_payment_id() -> None:
    assert _gateway(lambda _: httpx.Response(404)).get_payment("10") is None

    def unexpected(_: httpx.Request) -> httpx.Response:
        raise AssertionError("id malformado nao pode virar requisicao")

    for payment_id in ("../users/me", "1?x=1", "", "١٢"):
        assert _gateway(unexpected).get_payment(payment_id) is None


def test_refund_is_full_and_idempotent_per_payment() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, request.url.path) == ("POST", "/v1/payments/10/refunds")
        assert request.headers["x-idempotency-key"] == "refund-10"
        assert request.content == b""
        return httpx.Response(201, json={"id": 1})

    _gateway(handler).refund("10")


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("timeout", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        lambda _: httpx.Response(401, json={"message": "invalid"}),
        lambda _: httpx.Response(500),
        lambda _: httpx.Response(200, text="not json"),
        lambda _: httpx.Response(200, json={}),
        _timeout,
    ],
)
def test_provider_errors_become_gateway_error(handler: Handler) -> None:
    gateway = _gateway(handler)

    with pytest.raises(PaymentGatewayError):
        gateway.create_checkout(BUDGET, URLS)
    with pytest.raises(PaymentGatewayError):
        gateway.get_payment("10")


def test_refund_error_logs_the_provider_reason(caplog: pytest.LogCaptureFixture) -> None:
    reason = {"message": "Unauthorized use of live credentials"}

    with pytest.raises(PaymentGatewayError):
        _gateway(lambda _: httpx.Response(401, json=reason)).refund("10")

    assert reason["message"] in caplog.text
