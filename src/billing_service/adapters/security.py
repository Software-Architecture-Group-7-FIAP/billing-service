import jwt

from billing_service.domain.exceptions import UnauthorizedError

# Mesmo contrato do token emitido pelo os-service (adapters/security.py de la).
ISSUER = "os-service"
AUDIENCE = "gateway"


def verify_admin_token(token: str, secret: str) -> str:
    """Valida o JWT do admin e devolve o `sub`. O authorizer do API Gateway so aceita RSA, entao
    esta e a unica validacao."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError as error:
        raise UnauthorizedError("Token inválido") from error
    return str(claims["sub"])
