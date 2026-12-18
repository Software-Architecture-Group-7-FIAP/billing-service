"""Contratos HTTP. Tipos e limites aqui; regras de negocio ficam no dominio."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from billing_service.domain.budget import BudgetLine, BudgetStatus


class OrmModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class BudgetLineIn(BaseModel):
    """Mesmo formato das linhas da cotacao do execution-service (o `total` de la e ignorado)."""

    kind: Literal["service", "product"]
    item_id: Annotated[str, Field(min_length=1, max_length=64)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    quantity: Annotated[int, Field(gt=0, le=10_000)]
    unit_price: Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]

    def to_domain(self) -> BudgetLine:
        return BudgetLine(**self.model_dump())


class BudgetIn(BaseModel):
    service_order_id: Annotated[int, Field(gt=0)]
    customer_name: Annotated[str, Field(min_length=1, max_length=120)]
    lines: Annotated[list[BudgetLineIn], Field(min_length=1, max_length=100)]


class BudgetLineOut(OrmModel):
    kind: str
    item_id: str
    name: str
    quantity: int
    unit_price: Decimal
    total: Decimal


class BudgetOut(OrmModel):
    id: str
    service_order_id: int
    customer_name: str
    status: BudgetStatus
    lines: list[BudgetLineOut]
    total: Decimal
    payment_id: str | None
    created_at: datetime
    updated_at: datetime


class IssuedBudgetOut(BudgetOut):
    approval_url: str
