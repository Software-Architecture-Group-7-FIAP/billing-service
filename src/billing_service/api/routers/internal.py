"""API interna (os-service e saga). Protegida por token compartilhado em header.

Os mesmos casos de uso serao chamados pelos consumidores SQS na 5.5; por isso sao idempotentes.
"""

from fastapi import APIRouter, Depends

from billing_service.api.deps import Budgets, Payments, require_internal_token
from billing_service.api.schemas import BudgetIn, BudgetOut, IssuedBudgetOut

router = APIRouter(
    prefix="/internal/budgets", tags=["internal"], dependencies=[Depends(require_internal_token)]
)


@router.post("", response_model=IssuedBudgetOut)
def create(body: BudgetIn, budgets: Budgets) -> IssuedBudgetOut:
    """Cria o orcamento da OS (ou devolve o que ja esta aberto) com um link de aprovacao."""
    issued = budgets.create(
        body.service_order_id, body.customer_name, [line.to_domain() for line in body.lines]
    )
    budget = BudgetOut.model_validate(issued.budget)
    return IssuedBudgetOut(**budget.model_dump(), approval_url=issued.approval_url)


@router.get("/{service_order_id}", response_model=BudgetOut)
def current(service_order_id: int, budgets: Budgets) -> BudgetOut:
    return BudgetOut.model_validate(budgets.current(service_order_id))


@router.post("/{service_order_id}/cancel", response_model=BudgetOut)
def cancel(service_order_id: int, budgets: Budgets) -> BudgetOut:
    """Compensacao: cancela o orcamento nao pago (409 se pago: usar refund)."""
    return BudgetOut.model_validate(budgets.cancel(service_order_id))


@router.post("/{service_order_id}/refund", response_model=BudgetOut)
def refund(service_order_id: int, payments: Payments) -> BudgetOut:
    """Compensacao: reembolso total do pagamento (502 se o provedor falhar; continua pago)."""
    return BudgetOut.model_validate(payments.refund(service_order_id))
