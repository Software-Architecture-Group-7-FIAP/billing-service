"""Envelope das mensagens da saga. `saga_id` e o correlation id entre os servicos."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict

from billing_service.domain.budget import Budget, BudgetStatus
from billing_service.domain.exceptions import ValidationError

# Decisoes do cliente. Cancelamento e reembolso sao respostas a comandos, nao eventos.
CUSTOMER_EVENTS = {
    BudgetStatus.AWAITING_PAYMENT: "BudgetApproved",
    BudgetStatus.REJECTED: "BudgetRejected",
    BudgetStatus.PAID: "BudgetPaid",
    BudgetStatus.PAYMENT_REFUSED: "PaymentRefused",
}


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    type: str
    saga_id: str | None = None
    service_order_id: int | None = None
    occurred_at: datetime
    data: dict[str, Any] = {}
    # Cabecalhos W3C do trace de quem gerou a mensagem.
    trace: dict[str, str] = {}

    def reply(self, kind: str, now: datetime, **data: Any) -> "Message":
        """Id derivado do comando: repetir o comando repete a resposta, sem duplicar o efeito."""
        return Message(
            id=str(uuid5(UUID(self.id), kind)),
            type=kind,
            saga_id=self.saga_id,
            service_order_id=self.service_order_id,
            occurred_at=now,
            data=data,
        )

    @property
    def group(self) -> str:
        """Ordem FIFO por OS."""
        return str(self.service_order_id)

    def order_id(self) -> int:
        if self.service_order_id is None:
            raise ValidationError(f"{self.type} sem OS")
        return self.service_order_id


def customer_event(budget: Budget) -> Message | None:
    """Evento do status atual. Orcamento criado fora da saga (API interna) nao gera evento."""
    kind = CUSTOMER_EVENTS.get(budget.status)
    if kind is None or budget.saga_id is None:
        return None
    return Message(
        id=str(uuid4()),
        type=kind,
        saga_id=budget.saga_id,
        service_order_id=budget.service_order_id,
        occurred_at=budget.updated_at,
    )
