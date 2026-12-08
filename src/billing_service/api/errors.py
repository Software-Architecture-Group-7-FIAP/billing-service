from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from billing_service.api.pages import message_page
from billing_service.domain.exceptions import DomainError

_STATUS = {
    "validation_error": 422,
    "not_found": 404,
    "conflict": 409,
    "unauthorized": 401,
    "payment_gateway_error": 502,
}


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain_error(request: Request, error: DomainError) -> Response:
        status = _STATUS.get(error.code, 400)
        # As rotas /public sao abertas pelo cliente no navegador.
        if "/public/" in request.url.path:
            return message_page("Não foi possível continuar", error.message, status)
        return JSONResponse(
            status_code=status, content={"detail": error.message, "code": error.code}
        )
