"""Primitivas de segurança: BCrypt, JWT de acesso, tokens opacos e hash SHA-256.

Equivalente a `JwtUtil` e às partes de hash do `AuthService` do Spring.
"""

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings

BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    """BCrypt com custo 10 (padrão do Spring). Gera prefixo $2b$."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    """Aceita hashes $2a$/$2b$ (inclusive os gerados pelo Spring)."""
    raw = password.encode("utf-8")
    if len(raw) > BCRYPT_MAX_BYTES:  # BCrypt ignoraria o excedente; nunca confere (D6)
        return False
    try:
        return bcrypt.checkpw(raw, password_hash.encode())
    except ValueError:
        return False


_dummy_hash: str | None = None


def dummy_password_hash() -> str:
    """Hash descartável para igualar o tempo do login quando não há senha a conferir."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(f"dummy-{uuid.uuid4()}")
    return _dummy_hash


def create_access_token(email: str, *, now: datetime | None = None) -> str:
    settings = get_settings()
    issued = now or datetime.now(UTC)
    payload = {
        "sub": email,
        "iat": issued,
        "exp": issued + timedelta(milliseconds=settings.jwt_expiration),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> str | None:
    """Devolve o e-mail (sub) se assinatura e expiração forem válidas; senão None."""
    try:
        payload = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        return None
    sub = payload.get("sub")
    return sub if isinstance(sub, str) and sub else None


def generate_opaque_token() -> str:
    """48 bytes aleatórios em base64url sem padding (refresh e reset)."""
    return base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")


def hash_token(raw: str) -> str:
    """SHA-256 em hex. É o que vai para o banco; o valor cru nunca é persistido."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def refresh_token_expiry(*, now: datetime | None = None) -> datetime:
    """Expiração do refresh como datetime ingênuo em UTC (colunas sem timezone)."""
    base = now or utcnow()
    return base + timedelta(milliseconds=get_settings().jwt_refresh_expiration)


def utcnow() -> datetime:
    """UTC sem tzinfo, para casar com as colunas TIMESTAMP sem timezone."""
    return datetime.now(UTC).replace(tzinfo=None)
