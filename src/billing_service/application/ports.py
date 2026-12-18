"""Portas da camada de aplicacao: persistencia e provedor de pagamento."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from billing_service.domain.budget import Budget, BudgetStatus

Clock = Callable[[], datetime]
PublicUrl = Callable[[str], str]
# Avisa o relay de que ha evento novo no outbox.
Notify = Callable[[], None]


class PaymentStatus(StrEnum):
    APPROVED = "approved"
    REFUSED = "refused"
    PENDING = "pending"
    REFUNDED = "refunded"


@dataclass(frozen=True)
class Payment:
    id: str
    status: PaymentStatus
    external_reference: str
    amount: Decimal
    currency: str = "BRL"


@dataclass(frozen=True)
class CheckoutUrls:
    result: str
    webhook: str


@dataclass(frozen=True)
class ApprovalToken:
    """So o hash e guardado: quem le a tabela nao consegue montar o link."""

    token_hash: str
    expires_at: datetime


class BudgetRepository(Protocol):
    def add(self, budget: Budget, approval: ApprovalToken, replaces: str | None) -> bool:
        """Grava e torna corrente da OS. False se outra criacao concorrente ganhou."""
        ...

    def add_approval(self, budget_id: str, approval: ApprovalToken) -> None: ...
    def get(self, budget_id: str) -> Budget | None: ...
    def current(self, service_order_id: int) -> Budget | None: ...
    def by_approval(self, token_hash: str, now: datetime) -> Budget | None: ...
    def list(self) -> list[Budget]: ...

    def save(self, budget: Budget, expected: BudgetStatus) -> None:
        """Grava o evento da saga junto. ConflictError se o status gravado nao for o esperado."""
        ...


class PaymentGateway(Protocol):
    def create_checkout(self, budget: Budget, urls: CheckoutUrls) -> str: ...

    def get_payment(self, payment_id: str) -> Payment | None:
        """None se o pagamento nao existe no provedor."""
        ...

    def refund(self, payment_id: str) -> None:
        """Reembolso total, idempotente por pagamento."""
        ...
