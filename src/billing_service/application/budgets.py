import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256

from billing_service.application.ports import (
    ApprovalToken,
    BudgetRepository,
    CheckoutUrls,
    Clock,
    PaymentGateway,
    PublicUrl,
)
from billing_service.domain.budget import Budget, BudgetLine, BudgetStatus
from billing_service.domain.exceptions import ConflictError, NotFoundError

APPROVAL_TTL = timedelta(days=7)


def _hash(token: str) -> str:
    return sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class IssuedBudget:
    budget: Budget
    approval_url: str


class BudgetService:
    def __init__(
        self,
        budgets: BudgetRepository,
        gateway: PaymentGateway,
        public_url: PublicUrl,
        clock: Clock,
    ) -> None:
        self._budgets = budgets
        self._gateway = gateway
        self._public_url = public_url
        self._clock = clock

    def create(
        self,
        service_order_id: int,
        customer_name: str,
        lines: Sequence[BudgetLine],
        saga_id: str | None = None,
    ) -> IssuedBudget:
        """Idempotente por saga (fora dela, por OS enquanto o corrente estiver aberto). Como o token
        so existe como hash, a repeticao emite mais um link para o mesmo orcamento."""
        budget = Budget.create(service_order_id, customer_name, lines, self._clock(), saga_id)
        token = secrets.token_urlsafe(32)
        url = self._public_url(f"/public/budgets/{token}")
        approval = ApprovalToken(_hash(token), budget.created_at + APPROVAL_TTL)

        previous = self._budgets.current(service_order_id)
        if previous is None or not self._is_same(previous, saga_id):
            if self._budgets.add(budget, approval, replaces=previous.id if previous else None):
                return IssuedBudget(budget, url)
            previous = self.current(service_order_id)
            if not self._is_same(previous, saga_id):
                raise ConflictError("Orçamento alterado por outra operação")
        self._budgets.add_approval(previous.id, approval)
        return IssuedBudget(previous, url)

    @staticmethod
    def _is_same(previous: Budget, saga_id: str | None) -> bool:
        """Uma saga tem um unico orcamento, mesmo depois de encerrado: comando repetido nao abre
        outro."""
        if previous.saga_id == saga_id:
            return previous.is_open or saga_id is not None
        if previous.is_open:
            raise ConflictError("OS já tem orçamento aberto de outra saga")
        return False

    def get(self, budget_id: str) -> Budget:
        return self._found(self._budgets.get(budget_id))

    def current(self, service_order_id: int) -> Budget:
        return self._found(self._budgets.current(service_order_id))

    def list(self) -> list[Budget]:
        return self._budgets.list()

    def by_token(self, token: str) -> Budget:
        budget = self._budgets.by_approval(_hash(token), self._clock())
        if budget is None:
            raise NotFoundError("Link inválido ou expirado")
        return budget

    def approve(self, token: str) -> str:
        """Aprova e devolve a URL do checkout. Repetir devolve o mesmo checkout."""
        budget = self.by_token(token)
        if budget.status == BudgetStatus.AWAITING_APPROVAL:
            urls = CheckoutUrls(
                result=self._public_url("/public/payments/return"),
                webhook=self._public_url("/public/webhooks/mercadopago"),
            )
            approved = budget.approve(self._gateway.create_checkout(budget, urls), self._clock())
            try:
                self._budgets.save(approved, expected=budget.status)
                budget = approved
            except ConflictError:  # clique duplo: vale o checkout de quem gravou primeiro
                budget = self.get(budget.id)
        if budget.status != BudgetStatus.AWAITING_PAYMENT or budget.checkout_url is None:
            raise ConflictError(f"Orçamento não pode ser aprovado: {budget.status.value}")
        return budget.checkout_url

    def reject(self, token: str) -> Budget:
        budget = self.by_token(token)
        if budget.status == BudgetStatus.REJECTED:
            return budget
        return self._save(budget.reject(self._clock()), budget.status)

    def cancel(self, service_order_id: int) -> Budget:
        """Compensacao da saga. Orcamento pago da conflito: precisa de reembolso."""
        budget = self.current(service_order_id)
        if budget.is_closed:
            return budget
        return self._save(budget.cancel(self._clock()), budget.status)

    def _save(self, budget: Budget, expected: BudgetStatus) -> Budget:
        self._budgets.save(budget, expected=expected)
        return budget

    @staticmethod
    def _found(budget: Budget | None) -> Budget:
        if budget is None:
            raise NotFoundError("Orçamento não encontrado")
        return budget
