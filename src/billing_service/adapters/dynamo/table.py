"""Single-table DynamoDB: conexao, chaves e helpers.

| Entidade                 | PK                | SK      | GSI1PK / GSI1SK      |
|--------------------------|-------------------|---------|----------------------|
| Orcamento                | BUDGET#<id>       | META    | BUDGETS / created_at |
| Orcamento corrente da OS | ORDER#<os>        | CURRENT | -                    |
| Link de aprovacao        | APPROVAL#<sha256> | META    | -                    |
"""

from collections.abc import Mapping
from typing import Any

import boto3
from botocore.exceptions import ClientError

from billing_service.config import Settings

# boto3 nao tem tipos para o resource Table; o alias deixa explicito onde ele circula.
DynamoTable = Any
Item = Mapping[str, Any]

GSI1 = "GSI1"


def connect(settings: Settings) -> DynamoTable:
    resource = boto3.resource(
        "dynamodb", region_name=settings.aws_region, endpoint_url=settings.dynamodb_endpoint_url
    )
    return resource.Table(settings.table_name)


def key(pk: str, sk: str = "META") -> dict[str, str]:
    return {"PK": pk, "SK": sk}


def is_condition_failure(error: ClientError) -> bool:
    return error.response.get("Error", {}).get("Code") in {
        "ConditionalCheckFailedException",
        "TransactionCanceledException",
    }


def query_all(table: DynamoTable, **kwargs: Any) -> list[Item]:
    response = table.query(**kwargs)
    items = list(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.query(**kwargs, ExclusiveStartKey=response["LastEvaluatedKey"])
        items = [*items, *response.get("Items", [])]
    return items


def transact_put(table: DynamoTable, puts: list[dict[str, Any]]) -> None:
    """TransactWriteItems pelo client do resource (aceita tipos Python nativos)."""
    table.meta.client.transact_write_items(
        TransactItems=[{"Put": {"TableName": table.name, **put}} for put in puts]
    )
