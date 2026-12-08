"""Health sem tocar DynamoDB nem Mercado Pago: probe frequente nao gera custo nem depende deles."""

from fastapi import APIRouter, Depends

from billing_service import telemetry

router = APIRouter(prefix="/health", tags=["health"], dependencies=[Depends(telemetry.ignore)])


@router.get("/live")
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def readiness() -> dict[str, str]:
    return {"status": "ok"}
