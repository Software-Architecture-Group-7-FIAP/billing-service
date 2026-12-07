"""Transacao concorrente (TransactionConflict) e repetida; condicao falsa, nao."""

from typing import Any

import pytest
from botocore.exceptions import ClientError

from billing_service.adapters.dynamo.table import is_condition_failure, transact_put
from billing_service.domain.exceptions import ConflictError


def _cancelled(reason: str) -> ClientError:
    response: Any = {
        "Error": {"Code": "TransactionCanceledException", "Message": reason},
        "CancellationReasons": [{"Code": "None"}, {"Code": reason}],
    }
    return ClientError(response, "TransactWriteItems")


class FakeTable:
    name = "t"

    def __init__(self, *errors: ClientError) -> None:
        self.errors = list(errors)
        self.calls = 0
        self.meta = self
        self.client = self

    def transact_write_items(self, TransactItems: list[object]) -> None:  # noqa: N803
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)


def test_conflict_is_retried() -> None:
    table = FakeTable(_cancelled("TransactionConflict"))

    transact_put(table, [], backoff=0)

    assert table.calls == 2


def test_persistent_conflict_becomes_domain_error() -> None:
    with pytest.raises(ConflictError):
        transact_put(FakeTable(*[_cancelled("TransactionConflict")] * 10), [], backoff=0)


def test_false_condition_is_not_retried() -> None:
    table = FakeTable(_cancelled("ConditionalCheckFailed"))

    with pytest.raises(ClientError) as error:
        transact_put(table, [], backoff=0)

    assert table.calls == 1
    assert is_condition_failure(error.value)
