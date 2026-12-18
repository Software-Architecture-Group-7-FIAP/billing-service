"""Confirmacao e reembolso. Retorno do checkout e webhook so informam um id: o estado vem sempre da
consulta ao provedor com a nossa credencial."""

import logging
from enum import StrEnum

from billing_service.application.ports import (
    BudgetRepository,
    Clock,
    Payment,
    PaymentGateway,
    PaymentStatus,
)
from billing_service.domain.budget import Budget, BudgetStatus
from billing_service.domain.exceptions import ConflictError, NotFoundError

logger = logging.getLogger(__name__)

CURRENCY = "BRL"  # a preferencia do checkout pede BRL


class PaymentOutcome(StrEnum):
    PAID = "paid"
    REFUSED = "refused"
    PENDING = "pending"
    REFUNDED = "refunded"
    IGNORED = "ignored"


class PaymentService:
    def __init__(self, budgets: BudgetRepository, gateway: PaymentGateway, clock: Clock) -> None:
        self._budgets = budgets
        self._gateway = gateway
        self._clock = clock

    def confirm(self, payment_id: str) -> PaymentOutcome:
        payment = self._gateway.get_payment(payment_id)
        if payment is None:
            return PaymentOutcome.IGNORED
        try:
            return self._apply(payment)
        except ConflictError:  # retorno e webhook juntos: reavalia com o estado ja gravado
            return self._apply(payment)

    def _apply(self, payment: Payment) -> PaymentOutcome:
        budget = self._budgets.get(payment.external_reference)
        if budget is None:
            logger.warning("Pagamento %s nao corresponde a um orcamento", payment.id)
            return PaymentOutcome.IGNORED
        if payment.amount != budget.total or payment.currency != CURRENCY:
            return self._mismatched(payment)
        if payment.status == PaymentStatus.APPROVED:
            return self._approved(budget, payment)
        if payment.status == PaymentStatus.REFUSED:
            if budget.status == BudgetStatus.AWAITING_PAYMENT:
                refused = budget.refuse_payment(payment.id, self._clock())
                self._budgets.save(refused, expected=budget.status)
            return PaymentOutcome.REFUSED
        if payment.status == PaymentStatus.REFUNDED:
            return PaymentOutcome.REFUNDED
        return PaymentOutcome.PENDING

    def _mismatched(self, payment: Payment) -> PaymentOutcome:
        """Valor ou moeda diferente do orcamento: nao paga a OS. Se o dinheiro ja saiu, devolve."""
        logger.warning("Pagamento %s com valor ou moeda diferente do orcamento", payment.id)
        if payment.status != PaymentStatus.APPROVED:
            return PaymentOutcome.IGNORED
        self._gateway.refund(payment.id)
        return PaymentOutcome.REFUNDED

    def _approved(self, budget: Budget, payment: Payment) -> PaymentOutcome:
        if budget.status == BudgetStatus.AWAITING_PAYMENT:
            self._budgets.save(budget.pay(payment.id, self._clock()), expected=budget.status)
            return PaymentOutcome.PAID
        if budget.status == BudgetStatus.PAID and budget.payment_id == payment.id:
            return PaymentOutcome.PAID
        # Cliente pagou depois do cancelamento/recusa, ou pagou duas vezes: devolve o dinheiro.
        logger.warning("Pagamento %s fora de hora (%s): reembolsando", payment.id, budget.status)
        self._gateway.refund(payment.id)
        return PaymentOutcome.REFUNDED

    def refund(self, service_order_id: int) -> Budget:
        """Compensacao da saga. Falha do provedor mantem o orcamento pago."""
        budget = self._budgets.current(service_order_id)
        if budget is None:
            raise NotFoundError("Orçamento não encontrado")
        if budget.status == BudgetStatus.REFUNDED:
            return budget
        refunded = budget.refund(self._clock())
        if budget.payment_id is None:
            raise ConflictError("Orçamento sem pagamento registrado")
        # Ja devolvido no provedor (painel, ou queda antes de gravar): so atualiza o orcamento.
        payment = self._gateway.get_payment(budget.payment_id)
        if payment is None or payment.status != PaymentStatus.REFUNDED:
            self._gateway.refund(budget.payment_id)
        self._budgets.save(refunded, expected=budget.status)
        return refunded
