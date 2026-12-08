"""Configuracao por variaveis de ambiente (prefixo BILL_).

Segredos: valor direto (local/testes) ou nome de parametro SSM (nuvem), lido com a role da EC2.
"""

from functools import lru_cache
from typing import Literal, Self

import boto3
from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BILL_", extra="ignore")

    environment: str = "local"
    aws_region: str = "us-east-1"

    table_name: str = "auto-shop-billing-local"
    # DynamoDB Local (k3d). Vazio na nuvem: endpoint publico da AWS.
    dynamodb_endpoint_url: str | None = None

    # Base dos links publicos: URL completa (local) ou API Gateway (SSM) + prefixo do ingress.
    public_base_url: str | None = None
    gateway_url_parameter: str | None = None
    public_base_path: str = ""
    # Endereco do front, para o link "Acompanhar o reparo". Vazio: paginas sem o link.
    site_url: str | None = None

    payment_provider: Literal["mercadopago", "simulator"] = "simulator"
    mp_access_token: SecretStr | None = None
    mp_access_token_parameter: str | None = None
    # True usa sandbox_init_point; False usa init_point.
    mp_sandbox: bool = False

    # JWT do admin emitido pelo os-service (segredo no SSM do os-service).
    jwt_secret: SecretStr | None = None
    jwt_secret_parameter: str | None = None

    internal_token: SecretStr | None = None
    internal_token_parameter: str | None = None

    # Fila de comandos da saga e topico de eventos. Sem fila, os consumidores nao sobem.
    queue_name: str | None = None
    events_topic_arn: str | None = None
    events_topic_arn_parameter: str | None = None

    @model_validator(mode="after")
    def _simulator_is_local_only(self) -> Self:
        if self.payment_provider == "simulator" and self.environment != "local":
            raise ValueError("O simulador de pagamento so pode ser usado no ambiente local")
        return self


@lru_cache
def ssm_value(name: str, region: str) -> str:
    response = boto3.client("ssm", region_name=region).get_parameter(Name=name, WithDecryption=True)
    return str(response["Parameter"]["Value"])


def resolve(settings: Settings, value: SecretStr | None, parameter: str | None) -> str:
    if value is not None:
        return value.get_secret_value()
    if parameter:
        return ssm_value(parameter, settings.aws_region)
    raise RuntimeError("Configuracao ausente: defina o valor ou o parametro SSM")


@lru_cache
def get_settings() -> Settings:
    return Settings()
