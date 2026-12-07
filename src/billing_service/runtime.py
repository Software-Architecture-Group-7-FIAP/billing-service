"""Recursos do processo criados sob demanda (tabela, segredos, provedor de pagamento), para nao
exigir AWS no import e permitir injecao nos testes."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property

from billing_service.adapters.dynamo.table import DynamoTable, connect
from billing_service.adapters.payments.mercadopago import MercadoPagoGateway
from billing_service.adapters.payments.simulator import SimulatorGateway
from billing_service.application.ports import Clock, PaymentGateway
from billing_service.config import Settings, resolve, ssm_value
from billing_service.domain.exceptions import PaymentGatewayError

# Valor inicial gravado pelo Terraform (infra/terraform/secrets.tf).
MP_TOKEN_PLACEHOLDER = "PLACEHOLDER"


def utc_now() -> datetime:
    return datetime.now(UTC)


@dataclass
class Runtime:
    settings: Settings
    _table: DynamoTable | None = field(default=None)
    _gateway: PaymentGateway | None = field(default=None)
    clock: Clock = utc_now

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
