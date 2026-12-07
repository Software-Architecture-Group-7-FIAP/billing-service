"""Consulta de orcamentos pelo admin."""

from fastapi import APIRouter, Depends

from billing_service.api.deps import Budgets, require_admin
from billing_service.api.schemas import BudgetOut

router = APIRouter(prefix="/budgets", tags=["budgets"], dependencies=[Depends(require_admin)])


@router.get("", response_model=list[BudgetOut])
def list_budgets(budgets: Budgets) -> list[BudgetOut]:
    """Mais recentes primeiro."""
    return [BudgetOut.model_validate(budget) for budget in budgets.list()]


@router.get("/{budget_id}", response_model=BudgetOut)
def get_budget(budget_id: str, budgets: Budgets) -> BudgetOut:
    return BudgetOut.model_validate(budgets.get(budget_id))
