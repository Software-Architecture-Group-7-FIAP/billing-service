"""Provedor de pagamento falso, so para o ambiente local e testes. Sem estado: o id do pagamento
carrega o resultado, o orcamento e o valor em centavos."""

import re

from billing_service.application.ports import CheckoutUrls, Payment, PaymentStatus, PublicUrl
from billing_service.domain.budget import Budget

_PAYMENT_ID = re.compile(r"sim-(approved|refused)-([0-9a-f]+)-(\d+)", re.ASCII)


def simulated_payment_id(budget: Budget, status: PaymentStatus) -> str:
    return f"sim-{status.value}-{budget.id}-{int(budget.total * 100)}"


class SimulatorGateway:
    def __init__(self, public_url: PublicUrl) -> None:
        self._public_url = public_url

    def create_checkout(self, budget: Budget, urls: CheckoutUrls) -> str:
        return self._public_url(f"/public/simulator/{budget.id}")

    def get_payment(self, payment_id: str) -> Payment | None:
        match = _PAYMENT_ID.fullmatch(payment_id)
        if match is None:
            return None
        status, budget_id, cents = match.groups()
        return Payment(payment_id, PaymentStatus(status), budget_id, Budget.money(cents) / 100)

    def refund(self, payment_id: str) -> None:
        """Nada a devolver no simulador."""
