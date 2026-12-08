"""Cria a tabela DynamoDB se nao existir. So para ambiente local (DynamoDB Local no k3d) e testes:
na nuvem a tabela vem do Terraform (infra/terraform/tables.tf), com o mesmo esquema.

Uso: python -m billing_service.bootstrap
"""

from typing import Any

import boto3

from billing_service.adapters.dynamo.table import GSI1
from billing_service.config import Settings, get_settings


def _key_schema(hash_key: str, range_key: str) -> list[dict[str, str]]:
    return [
        {"AttributeName": hash_key, "KeyType": "HASH"},
        {"AttributeName": range_key, "KeyType": "RANGE"},
    ]


def create_table(resource: Any, name: str) -> bool:
    """Devolve True se criou, False se ja existia."""
    if name in resource.meta.client.list_tables()["TableNames"]:
        return False
    table = resource.create_table(
        TableName=name,
        BillingMode="PAY_PER_REQUEST",
        KeySchema=_key_schema("PK", "SK"),
        AttributeDefinitions=[
            {"AttributeName": attribute, "AttributeType": "S"}
            for attribute in ("PK", "SK", "GSI1PK", "GSI1SK")
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": GSI1,
                "KeySchema": _key_schema("GSI1PK", "GSI1SK"),
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
    )
    table.wait_until_exists()
    return True


def main(settings: Settings | None = None) -> bool:
    current = settings or get_settings()
    resource = boto3.resource(
        "dynamodb", region_name=current.aws_region, endpoint_url=current.dynamodb_endpoint_url
    )
    return create_table(resource, current.table_name)


if __name__ == "__main__":  # pragma: no cover
    main()
