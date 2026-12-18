from datetime import UTC, datetime
from decimal import Decimal

import pytest

from billing_service.domain.budget import Budget, BudgetLine
from billing_service.domain.exceptions import ConflictError, ValidationError

NOW = datetime(2026, 12, 7, tzinfo=UTC)
LINE = BudgetLine("product", "p1", "Óleo", 3, Decimal("0.10"))


@pytest.mark.parametrize(
    ("order_id", "name", "lines"),
    [
        (0, "Maria", [LINE]),
        (1, " ", [LINE]),
        (1, "Maria", []),
        (1, "Maria", [BudgetLine("product", "p1", "Óleo", 1, Decimal(0))]),
    ],
)
def test_create_validates(order_id: int, name: str, lines: list[BudgetLine]) -> None:
    with pytest.raises(ValidationError):
        Budget.create(order_id, name, lines, NOW)


def test_total_is_exact_and_transitions_are_guarded() -> None:
    budget = Budget.create(1, " Maria ", [LINE], NOW)

    assert (budget.customer_name, budget.total) == ("Maria", Decimal("0.30"))
    for invalid in (
        lambda: budget.pay("1", NOW),
        lambda: budget.refund(NOW),
        lambda: budget.reject(NOW).approve("url", NOW),
        lambda: budget.approve("url", NOW).pay("1", NOW).cancel(NOW),
    ):
        with pytest.raises(ConflictError):
            invalid()
