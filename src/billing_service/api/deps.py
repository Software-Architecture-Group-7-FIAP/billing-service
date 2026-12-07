"""Injecao de dependencias: servicos sobre a tabela e o provedor de pagamento, e autenticacao."""

import secrets
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from billing_service.adapters.dynamo.budgets_repo import DynamoBudgetRepository
from billing_service.adapters.security import verify_admin_token
from billing_service.application.budgets import BudgetService
from billing_service.application.payments import PaymentService
from billing_service.domain.exceptions import UnauthorizedError
from billing_service.runtime import Runtime

_bearer = HTTPBearer(auto_error=False)


def get_runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


CurrentRuntime = Annotated[Runtime, Depends(get_runtime)]


def require_admin(
    runtime: CurrentRuntime,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    if credentials is None:
        raise UnauthorizedError("Token ausente")
    return verify_admin_token(credentials.credentials, runtime.jwt_secret())


def require_internal_token(
    runtime: CurrentRuntime, x_internal_token: Annotated[str | None, Header()] = None
) -> None:
    expected = runtime.internal_token().encode()
    if x_internal_token is None or not secrets.compare_digest(x_internal_token.encode(), expected):
        raise UnauthorizedError("Token interno inválido")


def get_budgets(runtime: CurrentRuntime) -> BudgetService:
    return BudgetService(
        DynamoBudgetRepository(runtime.table), runtime.gateway, runtime.public_url, runtime.clock
    )


def get_payments(runtime: CurrentRuntime) -> PaymentService:
    return PaymentService(DynamoBudgetRepository(runtime.table), runtime.gateway, runtime.clock)


Budgets = Annotated[BudgetService, Depends(get_budgets)]
Payments = Annotated[PaymentService, Depends(get_payments)]
