from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from threading import Event

from fastapi import FastAPI

from billing_service.adapters.dynamo.table import DynamoTable
from billing_service.api.errors import register_error_handlers
from billing_service.api.routers import budgets, health, internal, public, simulator
from billing_service.application.ports import Clock, PaymentGateway
from billing_service.config import Settings, get_settings
from billing_service.runtime import Runtime, utc_now


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    runtime: Runtime = app.state.runtime
    stop = Event()
    if runtime.settings.queue_name:
        runtime.start_messaging(stop)
    yield
    stop.set()


def create_app(
    settings: Settings | None = None,
    table: DynamoTable | None = None,
    gateway: PaymentGateway | None = None,
    clock: Clock = utc_now,
) -> FastAPI:
    current = settings or get_settings()
    app = FastAPI(title="billing-service", version=version("billing-service"), lifespan=_lifespan)
    app.state.runtime = Runtime(current, table, gateway, clock)
    register_error_handlers(app)
    for router in (health, budgets, internal, public):
        app.include_router(router.router)
    if current.payment_provider == "simulator":
        app.include_router(simulator.router)
    return app


app = create_app()
