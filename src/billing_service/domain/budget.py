"""Orcamento de uma OS e o seu pagamento. Os precos chegam prontos (cotacao do execution-service);
o total e sempre recalculado das linhas."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4

from billing_service.domain.exceptions import ConflictError, ValidationError

CENTS = Decimal("0.01")


class BudgetStatus(StrEnum):
    AWAITING_APPROVAL = "Aguardando aprovação"
    REJECTED = "Recusado"
    AWAITING_PAYMENT = "Aguardando pagamento"
    PAID = "Pago"
    PAYMENT_REFUSED = "Pagamento recusado"
    REFUNDED = "Reembolsado"
    CANCELLED = "Cancelado"


S = BudgetStatus

TRANSITIONS: dict[BudgetStatus, frozenset[BudgetStatus]] = {
    S.AWAITING_APPROVAL: frozenset({S.REJECTED, S.AWAITING_PAYMENT, S.CANCELLED}),
    S.AWAITING_PAYMENT: frozenset({S.PAID, S.PAYMENT_REFUSED, S.CANCELLED}),
    S.PAYMENT_REFUSED: frozenset({S.CANCELLED}),
    S.PAID: frozenset({S.REFUNDED}),
}

# Enquanto o orcamento corrente da OS estiver aqui, criar de novo devolve o mesmo.
OPEN_STATUSES = frozenset({S.AWAITING_APPROVAL, S.AWAITING_PAYMENT, S.PAID})
# Nada a compensar: cancelar de novo nao muda nem falha.
CLOSED_STATUSES = frozenset({S.REJECTED, S.CANCELLED, S.REFUNDED})


@dataclass(frozen=True)
class BudgetLine:
    kind: str
    item_id: str
    name: str
    quantity: int
    unit_price: Decimal

    @property
    def total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Budget:
    id: str
    service_order_id: int
    customer_name: str
    lines: tuple[BudgetLine, ...]
    created_at: datetime
    updated_at: datetime
    status: BudgetStatus = S.AWAITING_APPROVAL
    checkout_url: str | None = None
    payment_id: str | None = None
    saga_id: str | None = None

    @staticmethod
    def money(value: Decimal | int | float | str) -> Decimal:
        return Decimal(str(value)).quantize(CENTS)

    @classmethod
    def create(
        cls,
        service_order_id: int,
        customer_name: str,
        lines: Sequence[BudgetLine],
        now: datetime,
        saga_id: str | None = None,
    ) -> "Budget":
        if service_order_id <= 0:
            raise ValidationError("OS inválida")
        if not customer_name.strip():
            raise ValidationError("Nome do cliente é obrigatório")
        if not lines or any(line.quantity <= 0 or line.unit_price <= 0 for line in lines):
            raise ValidationError("Orçamento precisa de itens com quantidade e preço positivos")
        return cls(
            id=uuid4().hex,
            service_order_id=service_order_id,
            customer_name=customer_name.strip(),
            lines=tuple(lines),
            created_at=now,
            updated_at=now,
            saga_id=saga_id,
        )

    @property
    def total(self) -> Decimal:
        return self.money(sum((line.total for line in self.lines), Decimal(0)))

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES

    @property
    def is_closed(self) -> bool:
        return self.status in CLOSED_STATUSES

    def _move(self, to: BudgetStatus, now: datetime, **changes: object) -> "Budget":
        if to not in TRANSITIONS.get(self.status, frozenset()):
            raise ConflictError(f"Orçamento em '{self.status.value}' não pode ir para '{to.value}'")
        return replace(self, status=to, updated_at=now, **changes)

    def approve(self, checkout_url: str, now: datetime) -> "Budget":
        return self._move(S.AWAITING_PAYMENT, now, checkout_url=checkout_url)

    def reject(self, now: datetime) -> "Budget":
        return self._move(S.REJECTED, now)

    def pay(self, payment_id: str, now: datetime) -> "Budget":
        return self._move(S.PAID, now, payment_id=payment_id)

    def refuse_payment(self, payment_id: str, now: datetime) -> "Budget":
        return self._move(S.PAYMENT_REFUSED, now, payment_id=payment_id)

    def refund(self, now: datetime) -> "Budget":
        return self._move(S.REFUNDED, now)

    def cancel(self, now: datetime) -> "Budget":
        return self._move(S.CANCELLED, now)
