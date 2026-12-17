"""Mercado Pago Checkout Pro (preferences) via REST, sem SDK."""

import logging
from collections.abc import Callable
from typing import Any

import httpx

from billing_service.application.ports import CheckoutUrls, Payment, PaymentStatus
from billing_service.domain.budget import Budget
from billing_service.domain.exceptions import PaymentGatewayError

logger = logging.getLogger(__name__)

API_URL = "https://api.mercadopago.com"
TIMEOUT_SECONDS = 10

# Os demais (pending, in_process, authorized...) ainda podem mudar. `cancelled` tambem e expiracao
# de Pix ou boleto: fica pendente, e o cliente paga de novo pelo mesmo link.
_STATUS = {
    "approved": PaymentStatus.APPROVED,
    "rejected": PaymentStatus.REFUSED,
    "refunded": PaymentStatus.REFUNDED,
}


class MercadoPagoGateway:
    def __init__(
        self,
        access_token: Callable[[], str],
        sandbox: bool,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._access_token = access_token
        self._checkout_field = "sandbox_init_point" if sandbox else "init_point"
        self._client = httpx.Client(base_url=API_URL, timeout=TIMEOUT_SECONDS, transport=transport)

    def _request(
        self,
        method: str,
        path: str,
        json: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        auth = {"Authorization": f"Bearer {self._access_token()}"}
        try:
            return self._client.request(
                method, path, json=json, headers={**auth, **(headers or {})}
            )
        except httpx.HTTPError as error:
            raise PaymentGatewayError("Mercado Pago indisponível") from error

    @staticmethod
    def _require_success(response: httpx.Response) -> None:
        if not response.is_success:
            logger.warning("Mercado Pago %s: %r", response.status_code, response.text[:500])
            raise PaymentGatewayError(f"Mercado Pago respondeu {response.status_code}")

    def create_checkout(self, budget: Budget, urls: CheckoutUrls) -> str:
        response = self._request(
            "POST",
            "/checkout/preferences",
            json={
                "items": [
                    {
                        "id": line.item_id,
                        "title": line.name,
                        "quantity": line.quantity,
                        "unit_price": float(line.unit_price),
                        "currency_id": "BRL",
                    }
                    for line in budget.lines
                ],
                "external_reference": budget.id,
                "back_urls": dict.fromkeys(("success", "pending", "failure"), urls.result),
                "auto_return": "approved",
                "notification_url": urls.webhook,
            },
        )
        self._require_success(response)
        try:
            return str(response.json()[self._checkout_field])
        except (ValueError, KeyError) as error:
            raise PaymentGatewayError("Resposta inesperada do Mercado Pago") from error

    def get_payment(self, payment_id: str) -> Payment | None:
        # O id vem da internet (retorno/webhook) e entra na URL: so digitos.
        if not (payment_id.isascii() and payment_id.isdigit()):
            return None
        response = self._request("GET", f"/v1/payments/{payment_id}")
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        self._require_success(response)
        try:
            body = response.json()
            return Payment(
                id=payment_id,
                status=_STATUS.get(body["status"], PaymentStatus.PENDING),
                external_reference=str(body.get("external_reference") or ""),
                amount=Budget.money(body["transaction_amount"]),
                currency=str(body["currency_id"]),
            )
        except (ValueError, KeyError) as error:
            raise PaymentGatewayError("Resposta inesperada do Mercado Pago") from error

    def refund(self, payment_id: str) -> None:
        response = self._request(
            "POST",
            f"/v1/payments/{payment_id}/refunds",
            headers={"X-Idempotency-Key": f"refund-{payment_id}"},
        )
        self._require_success(response)
