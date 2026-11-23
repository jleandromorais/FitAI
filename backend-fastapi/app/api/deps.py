from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.clock import Clock
from app.core.database import get_db
from app.core.exceptions import UnauthorizedError
from app.models.user import User
from app.repositories.user import UserRepository

# auto_error=False: o FastAPI devolveria 403 sem token; queremos 401 (D1).
_bearer = HTTPBearer(auto_error=False, description="Access token JWT obtido em /auth/login")


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Bearer JWT -> User. Qualquer falha (sem token, inválido, expirado, usuário apagado) é 401."""
    if credentials is None:
        raise UnauthorizedError("Não autenticado.")
    email = security.decode_access_token(credentials.credentials)
    if email is None:
        raise UnauthorizedError("Token inválido ou expirado.")
    user = await UserRepository(db).get_by_email(email)
    if user is None:
        raise UnauthorizedError("Token inválido ou expirado.")
    return user


def get_clock() -> Clock:
    """Relógio da aplicação (UTC, D11). Os testes o substituem via `dependency_overrides`."""
    return security.utcnow
