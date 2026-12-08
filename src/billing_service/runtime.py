"""Recursos do processo criados sob demanda (tabela, segredos, provedor de pagamento), para nao
exigir AWS no import e permitir injecao nos testes."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from threading import Event, Thread
from typing import Any

import boto3

from billing_service.adapters.dynamo.budgets_repo import DynamoBudgetRepository
from billing_service.adapters.dynamo.outbox import DynamoOutbox
from billing_service.adapters.dynamo.table import DynamoTable, connect
from billing_service.adapters.messaging import OutboxRelay, SnsPublisher, SqsWorker, run_forever
from billing_service.adapters.payments.mercadopago import MercadoPagoGateway
from billing_service.adapters.payments.simulator import SimulatorGateway
from billing_service.application.budgets import BudgetService
from billing_service.application.commands import CommandHandler
from billing_service.application.payments import PaymentService
from billing_service.application.ports import Clock, PaymentGateway
from billing_service.config import Settings, resolve, ssm_value
from billing_service.domain.exceptions import PaymentGatewayError

# Valor inicial gravado pelo Terraform (infra/terraform/secrets.tf).
MP_TOKEN_PLACEHOLDER = "PLACEHOLDER"  # nosec B105 - marcador de "sem credencial", nao segredo


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runtime:
    settings: Settings
    _table: DynamoTable | None = field(default=None)
    _gateway: PaymentGateway | None = field(default=None)
    clock: Clock = utc_now
    outbox_signal: Event = field(default_factory=Event)

    @cached_property
    def table(self) -> DynamoTable:
        return self._table if self._table is not None else connect(self.settings)

    @cached_property
    def gateway(self) -> PaymentGateway:
        if self._gateway is not None:
            return self._gateway
        if self.settings.payment_provider == "simulator":
            return SimulatorGateway(self.public_url)
        return MercadoPagoGateway(self.mp_access_token, self.settings.mp_sandbox)

    def public_url(self, path: str) -> str:
        settings = self.settings
        if settings.public_base_url:
            return f"{settings.public_base_url}{path}"
        gateway_url = resolve(settings, None, settings.gateway_url_parameter)
        return f"{gateway_url}{settings.public_base_path}{path}"

    def jwt_secret(self) -> str:
        return resolve(self.settings, self.settings.jwt_secret, self.settings.jwt_secret_parameter)

    def internal_token(self) -> str:
        return resolve(
            self.settings, self.settings.internal_token, self.settings.internal_token_parameter
        )

    def mp_access_token(self) -> str:
        token = resolve(
            self.settings, self.settings.mp_access_token, self.settings.mp_access_token_parameter
        )
        if token == MP_TOKEN_PLACEHOLDER:
            # Sem cache do placeholder: a credencial gravada no SSM vale sem reiniciar o pod.
            ssm_value.cache_clear()
            raise PaymentGatewayError("Credencial do Mercado Pago não configurada")
        return token

    @cached_property
    def _budget_repository(self) -> DynamoBudgetRepository:
        return DynamoBudgetRepository(self.table, self.outbox_signal.set)

    @cached_property
    def budgets(self) -> BudgetService:
        return BudgetService(self._budget_repository, self.gateway, self.public_url, self.clock)

    @cached_property
    def payments(self) -> PaymentService:
        return PaymentService(self._budget_repository, self.gateway, self.clock)

    @cached_property
    def commands(self) -> CommandHandler:
        return CommandHandler(self.budgets, self.payments, self.clock)

    @cached_property
    def outbox(self) -> DynamoOutbox:
        return DynamoOutbox(self.table)

    @cached_property
    def _sqs(self) -> Any:
        return boto3.client("sqs", region_name=self.settings.aws_region)

    @cached_property
    def _sns(self) -> Any:
        return boto3.client("sns", region_name=self.settings.aws_region)

    @cached_property
    def publisher(self) -> SnsPublisher:
        settings = self.settings
        topic_arn = settings.events_topic_arn or resolve(
            settings, None, settings.events_topic_arn_parameter
        )
        return SnsPublisher(self._sns, topic_arn)

    @cached_property
    def worker(self) -> SqsWorker:
        queue_url = self._sqs.get_queue_url(QueueName=self.settings.queue_name)["QueueUrl"]
        return SqsWorker(self._sqs, queue_url, self.commands.handle, self.publisher)

    @cached_property
    def relay(self) -> OutboxRelay:
        return OutboxRelay(self.outbox, self.publisher, self.outbox_signal)

    def start_messaging(self, stop: Event) -> Thread:
        """Os recursos sao criados dentro do laco: fila ainda inexistente vira nova tentativa.
        Os clients AWS, antes das threads: cria-los em paralelo nao e seguro no boto3."""
        _ = (self.table, self._sqs, self._sns)
        steps = {
            "consumidor": lambda: self.worker.poll(),
            "outbox": lambda: self.relay.wait_and_flush(),
        }
        consumer, relay = (
            Thread(target=run_forever, args=(name, step, stop), name=name, daemon=True)
            for name, step in steps.items()
        )
        consumer.start()
        relay.start()
        return consumer
