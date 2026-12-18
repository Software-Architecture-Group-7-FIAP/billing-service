"""Outbox: o evento e gravado na mesma transacao do estado e publicado depois pelo relay.
Particao unica, lida com consistencia e na ordem de gravacao (volume pequeno)."""

from typing import Any

from boto3.dynamodb.conditions import Key

from billing_service import telemetry
from billing_service.adapters.dynamo.table import DynamoTable, key, query_all
from billing_service.application.messages import Message

PARTITION = "OUTBOX"


def _key(message: Message) -> dict[str, str]:
    return key(PARTITION, f"{message.occurred_at.isoformat()}#{message.id}")


def outbox_put(message: Message) -> dict[str, Any]:
    return {"Item": {**_key(message), "body": telemetry.traced(message).model_dump_json()}}


class DynamoOutbox:
    def __init__(self, table: DynamoTable) -> None:
        self._table = table

    def pending(self) -> list[Message]:
        items = query_all(
            self._table, KeyConditionExpression=Key("PK").eq(PARTITION), ConsistentRead=True
        )
        return [Message.model_validate_json(item["body"]) for item in items]

    def delete(self, message: Message) -> None:
        self._table.delete_item(Key=_key(message))
