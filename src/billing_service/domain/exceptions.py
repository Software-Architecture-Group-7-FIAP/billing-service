class DomainError(Exception):
    code = "domain_error"

    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(message)


class ValidationError(DomainError):
    code = "validation_error"


class NotFoundError(DomainError):
    code = "not_found"


class ConflictError(DomainError):
    code = "conflict"


class UnauthorizedError(DomainError):
    code = "unauthorized"


class PaymentGatewayError(DomainError):
    """Falha do provedor de pagamento (indisponivel, recusou a chamada ou sem credencial)."""

    code = "payment_gateway_error"
