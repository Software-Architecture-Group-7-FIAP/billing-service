"""Comandos da saga recebidos do os-service. Todos podem ser repetidos: falha levanta excecao, a
mensagem volta para a fila e, depois de 5 tentativas, vai para a DLQ."""

from decimal import Decimal

from pydantic import BaseModel

from billing_service.application.budgets import BudgetService
from billing_service.application.messages import Message
from billing_service.application.payments import PaymentService
from billing_service.application.ports import Clock
from billing_service.domain.budget import BudgetLine
from billing_service.domain.exceptions import ConflictError, NotFoundError, ValidationError


class _Line(BaseModel):
    kind: str
    item_id: str
    name: str
    quantity: int
    unit_price: Decimal


class _CreateBudget(BaseModel):
    customer_name: str
    lines: list[_Line]


class CommandHandler:
    def __init__(self, budgets: BudgetService, payments: PaymentService, clock: Clock) -> None:
        self._budgets = budgets
        self._payments = payments
        self._clock = clock

    def handle(self, command: Message) -> Message | None:
        """Executa e devolve a resposta a publicar."""
        match command.type:
            case "CreateBudget":
                return self._create(command)
            case "CloseBudget":
                return command.reply(
                    "BudgetClosed", self._clock(), budget_status=self._close(command)
                )
        raise ValidationError(f"Comando desconhecido: {command.type}")

    def _create(self, command: Message) -> Message:
        body = _CreateBudget.model_validate(command.data)
        lines = [BudgetLine(**line.model_dump()) for line in body.lines]
        issued = self._budgets.create(
            command.order_id(), body.customer_name, lines, command.saga_id
        )
        return command.reply(
            "BudgetCreated",
            self._clock(),
            approval_url=issued.approval_url,
            total=str(issued.budget.total),
        )

    def _close(self, command: Message) -> str | None:
        """Compensacao: cancela o que nao foi pago e reembolsa o que foi. None se a saga nao chegou
        a ter orcamento."""
        order_id = command.order_id()
        try:
            budget = self._budgets.current(order_id)
        except NotFoundError:
            return None
        if budget.saga_id != command.saga_id:
            return None
        try:
            return self._budgets.cancel(order_id).status.value
        except ConflictError:  # pago, talvez neste instante
            return self._payments.refund(order_id).status.value
