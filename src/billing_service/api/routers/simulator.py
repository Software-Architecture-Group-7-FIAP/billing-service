"""Checkout simulado. Registrado so quando BILL_PAYMENT_PROVIDER=simulator (ambiente local)."""

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse

from billing_service.adapters.payments.simulator import simulated_payment_id
from billing_service.api.deps import Budgets, CurrentRuntime
from billing_service.api.pages import simulator_page
from billing_service.application.ports import PaymentStatus

router = APIRouter(prefix="/public/simulator", tags=["simulator"])


@router.get("/{budget_id}", response_class=HTMLResponse)
def show(budget_id: str, budgets: Budgets) -> HTMLResponse:
    return simulator_page(budgets.get(budget_id))


@router.post("/{budget_id}/{result}", status_code=303, response_class=RedirectResponse)
def pay(
    budget_id: str,
    result: Literal["approved", "refused"],
    budgets: Budgets,
    runtime: CurrentRuntime,
) -> RedirectResponse:
    payment_id = simulated_payment_id(budgets.get(budget_id), PaymentStatus(result))
    return RedirectResponse(
        runtime.public_url(f"/public/payments/return?payment_id={payment_id}"), status_code=303
    )
