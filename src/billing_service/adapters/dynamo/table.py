"""Single-table DynamoDB: conexao, chaves e helpers.

| Entidade                 | PK                | SK      | GSI1PK / GSI1SK      |
|--------------------------|-------------------|---------|----------------------|
| Orcamento                | BUDGET#<id>       | META    | BUDGETS / created_at |
| Orcamento corrente da OS | ORDER#<os>        | CURRENT | -                    |
| Link de aprovacao        | APPROVAL#<sha256> | META    | -                    |
| Outbox                   | OUTBOX            | <ocorrido_em>#<id> | -         |
"""

import time
from collections.abc import Mapping
from typing import Any

import boto3
from botocore.exceptions import ClientError

from billing_service.config import Settings
from billing_service.domain.exceptions import ConflictError

# boto3 nao tem tipos para o resource Table; o alias deixa explicito onde ele circula.
DynamoTable = Any
Item = Mapping[str, Any]

GSI1 = "GSI1"
TRANSACT_ATTEMPTS = 4


def connect(settings: Settings) -> DynamoTable:
    resource = boto3.resource(
        "dynamodb", region_name=settings.aws_region, endpoint_url=settings.dynamodb_endpoint_url
    )
    return resource.Table(settings.table_name)


def key(pk: str, sk: str = "META") -> dict[str, str]:
    return {"PK": pk, "SK": sk}


def is_condition_failure(error: ClientError) -> bool:
    code = error.response.get("Error", {}).get("Code")
    return code == "ConditionalCheckFailedException" or (
        "ConditionalCheckFailed" in _cancellation_reasons(error)
    )


def _cancellation_reasons(error: ClientError) -> set[str]:
    reasons: Any = error.response.get("CancellationReasons", [])
    return {str(reason.get("Code")) for reason in reasons}


def query_all(table: DynamoTable, **kwargs: Any) -> list[Item]:
    response = table.query(**kwargs)
    items = list(response.get("Items", []))
    while "LastEvaluatedKey" in response:
        response = table.query(**kwargs, ExclusiveStartKey=response["LastEvaluatedKey"])
        items = [*items, *response.get("Items", [])]
    return items


def transact_put(table: DynamoTable, puts: list[dict[str, Any]], backoff: float = 0.05) -> None:
    """TransactWriteItems pelo client do resource (aceita tipos Python nativos). Colisao com outra
    transacao (TransactionConflict) e repetida; o boto3 nao faz isso sozinho."""
    items = [{"Put": {"TableName": table.name, **put}} for put in puts]
    for attempt in range(TRANSACT_ATTEMPTS):
        try:
            table.meta.client.transact_write_items(TransactItems=items)
            return
        except ClientError as error:
            reasons = _cancellation_reasons(error)
            if "ConditionalCheckFailed" in reasons or "TransactionConflict" not in reasons:
                raise
            time.sleep(backoff * 2**attempt)
    raise ConflictError("Registro em uso por outra operação; tente novamente")
