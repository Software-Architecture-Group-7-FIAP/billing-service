from datetime import datetime

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from billing_service.adapters.dynamo.outbox import outbox_put
from billing_service.adapters.dynamo.table import (
    GSI1,
    DynamoTable,
    Item,
    is_condition_failure,
    key,
    query_all,
    transact_put,
)
from billing_service.application.messages import customer_event
from billing_service.application.ports import ApprovalToken, Notify
from billing_service.domain.budget import Budget, BudgetLine, BudgetStatus
from billing_service.domain.exceptions import ConflictError


def _to_item(budget: Budget) -> dict[str, object]:
    created_at = budget.created_at.isoformat()
    return {
        **key(f"BUDGET#{budget.id}"),
        "GSI1PK": "BUDGETS",
        "GSI1SK": created_at,
        "id": budget.id,
        "service_order_id": budget.service_order_id,
        "customer_name": budget.customer_name,
        "lines": [
            {
                "kind": line.kind,
                "item_id": line.item_id,
                "name": line.name,
                "quantity": line.quantity,
                "unit_price": line.unit_price,
            }
            for line in budget.lines
        ],
        "total": budget.total,
        "status": budget.status.value,
        "created_at": created_at,
        "updated_at": budget.updated_at.isoformat(),
        "checkout_url": budget.checkout_url,
        "payment_id": budget.payment_id,
        "saga_id": budget.saga_id,
    }


def _from_item(item: Item) -> Budget:
    return Budget(
        id=item["id"],
        service_order_id=int(item["service_order_id"]),
        customer_name=item["customer_name"],
        lines=tuple(
            BudgetLine(
                kind=line["kind"],
                item_id=line["item_id"],
                name=line["name"],
                quantity=int(line["quantity"]),
                # DynamoDB normaliza numeros (30.00 -> 30); dinheiro volta com 2 casas.
                unit_price=Budget.money(line["unit_price"]),
            )
            for line in item["lines"]
        ),
        created_at=datetime.fromisoformat(item["created_at"]),
        updated_at=datetime.fromisoformat(item["updated_at"]),
        status=BudgetStatus(item["status"]),
        checkout_url=item.get("checkout_url"),
        payment_id=item.get("payment_id"),
        saga_id=item.get("saga_id"),
    )


def _approval_item(budget_id: str, approval: ApprovalToken) -> dict[str, str]:
    return {
        **key(f"APPROVAL#{approval.token_hash}"),
        "budget_id": budget_id,
        "expires_at": approval.expires_at.isoformat(),
    }


def _pointer_put(budget: Budget, replaces: str | None) -> dict[str, object]:
    """Ponteiro do orcamento corrente da OS, so se ninguem o trocou desde a leitura."""
    item = {**key(f"ORDER#{budget.service_order_id}", "CURRENT"), "budget_id": budget.id}
    if replaces is None:
        return {"Item": item, "ConditionExpression": "attribute_not_exists(PK)"}
    return {
        "Item": item,
        "ConditionExpression": "budget_id = :previous",
        "ExpressionAttributeValues": {":previous": replaces},
    }


class DynamoBudgetRepository:
    def __init__(self, table: DynamoTable, notify: Notify = lambda: None) -> None:
        self._table = table
        self._notify = notify

    def _item(self, item_key: dict[str, str]) -> Item | None:
        # Leitura consistente: retorno do checkout e webhook decidem pelo status atual.
        return self._table.get_item(Key=item_key, ConsistentRead=True).get("Item")

    def add(self, budget: Budget, approval: ApprovalToken, replaces: str | None) -> bool:
        try:
            transact_put(
                self._table,
                [
                    {"Item": _to_item(budget)},
                    _pointer_put(budget, replaces),
                    {"Item": _approval_item(budget.id, approval)},
                ],
            )
        except ClientError as error:
            if is_condition_failure(error):
                return False
            raise
        return True

    def add_approval(self, budget_id: str, approval: ApprovalToken) -> None:
        self._table.put_item(Item=_approval_item(budget_id, approval))

    def get(self, budget_id: str) -> Budget | None:
        item = self._item(key(f"BUDGET#{budget_id}"))
        return _from_item(item) if item else None

    def current(self, service_order_id: int) -> Budget | None:
        pointer = self._item(key(f"ORDER#{service_order_id}", "CURRENT"))
        return self.get(pointer["budget_id"]) if pointer else None

    def by_approval(self, token_hash: str, now: datetime) -> Budget | None:
        approval = self._item(key(f"APPROVAL#{token_hash}"))
        if approval is None or datetime.fromisoformat(approval["expires_at"]) <= now:
            return None
        return self.get(approval["budget_id"])

    def list(self) -> list[Budget]:
        """Mais recentes primeiro."""
        items = query_all(
            self._table,
            IndexName=GSI1,
            KeyConditionExpression=Key("GSI1PK").eq("BUDGETS"),
            ScanIndexForward=False,
        )
        return [_from_item(item) for item in items]

    def save(self, budget: Budget, expected: BudgetStatus) -> None:
        event = customer_event(budget)
        put = {
            "Item": _to_item(budget),
            "ConditionExpression": "#s = :expected",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {":expected": expected.value},
        }
        try:
            transact_put(self._table, [put, *([outbox_put(event)] if event else [])])
        except ClientError as error:
            if is_condition_failure(error):
                raise ConflictError("Orçamento alterado por outra operação") from error
            raise
        if event:
            self._notify()
