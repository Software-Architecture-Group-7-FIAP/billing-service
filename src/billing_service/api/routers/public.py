"""Rotas abertas pelo cliente (link com token) e pelo Mercado Pago, expostas no API Gateway."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ValidationError

from billing_service.api.deps import Budgets, CurrentRuntime, Payments
from billing_service.api.pages import budget_page, message_page, paid_page
from billing_service.application.payments import PaymentOutcome

router = APIRouter(prefix="/public", tags=["public"])

_OUTCOME = {
    PaymentOutcome.REFUSED: (
        "Pagamento recusado",
        "O pagamento não foi aprovado. Fale com a oficina para receber um novo orçamento.",
    ),
    PaymentOutcome.PENDING: (
        "Pagamento em processamento",
        "O pagamento ainda está em processamento. Não é preciso pagar de novo.",
    ),
    PaymentOutcome.REFUNDED: ("Pagamento devolvido", "O valor deste pagamento foi devolvido."),
    PaymentOutcome.IGNORED: (
        "Pagamento não concluído",
        "Abra de novo o link do orçamento para continuar.",
    ),
}


@router.get("/budgets/{token}", response_class=HTMLResponse)
def show_budget(token: str, budgets: Budgets, runtime: CurrentRuntime) -> HTMLResponse:
    return budget_page(budgets.by_token(token), token, runtime.settings.site_url)


@router.post("/budgets/{token}/approve", status_code=303, response_class=RedirectResponse)
def approve(token: str, budgets: Budgets) -> RedirectResponse:
    """Aprova e redireciona para o checkout."""
    return RedirectResponse(budgets.approve(token), status_code=303)


@router.post("/budgets/{token}/reject", status_code=303, response_class=RedirectResponse)
def reject(token: str, budgets: Budgets, runtime: CurrentRuntime) -> RedirectResponse:
    budgets.reject(token)
    return RedirectResponse(runtime.public_url(f"/public/budgets/{token}"), status_code=303)


@router.get("/payments/return", response_class=HTMLResponse)
def payment_return(
    payments: Payments, runtime: CurrentRuntime, payment_id: str = ""
) -> HTMLResponse:
    """Retorno do checkout. So o id e usado; o estado vem da consulta ao provedor. O id pode ser
    adivinhado, entao a pagina nao mostra dados do orcamento."""
    outcome = payments.confirm(payment_id)
    if outcome == PaymentOutcome.PAID:
        return paid_page("Pagamento confirmado.", runtime.settings.site_url)
    return message_page(*_OUTCOME[outcome])


class _NotificationData(BaseModel, coerce_numbers_to_str=True):
    id: str


class _Notification(BaseModel):
    type: str
    data: _NotificationData


async def _notified_payment(request: Request) -> str | None:
    try:
        notification = _Notification.model_validate_json(await request.body())
    except ValidationError:
        return None
    return notification.data.id if notification.type == "payment" else None


@router.post("/webhooks/mercadopago")
def mercadopago_webhook(
    payments: Payments, payment_id: Annotated[str | None, Depends(_notified_payment)]
) -> dict[str, str]:
    """Conteudo nunca e confiado: so dispara a consulta do pagamento. Responde 200 para o que nao
    interessa; se o provedor estiver fora, 502 para ele notificar de novo."""
    if payment_id is not None:
        payments.confirm(payment_id)
    return {"status": "ok"}
