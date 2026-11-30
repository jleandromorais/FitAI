"""Primitivas de segurança: BCrypt, JWT de acesso, tokens opacos e hash SHA-256.

Equivalente a `JwtUtil` e às partes de hash do `AuthService` do Spring.
"""

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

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


def jwt_algorithm(secret: str) -> str:
    """Algoritmo pelo tamanho da chave, como o `Keys.hmacShaKeyFor` + `signWith` do Spring.

    O frontend (`frontend/lib/auth-jwt.ts`, usado pelo `proxy.ts` e pelas rotas de fotos)
    confere o token com essa mesma regra; HS256 fixo quebraria com segredos de 48+ bytes.
    """
    size = len(secret.encode("utf-8"))
    if size >= 64:
        return "HS512"
    if size >= 48:
        return "HS384"
    return "HS256"


class AccessClaims(NamedTuple):
    email: str
    version: int


def create_access_token(email: str, version: int, *, now: datetime | None = None) -> str:
    """`ver` = `users.token_version` no momento da emissão (M3; o Spring não tem esse claim)."""
    settings = get_settings()
    issued = now or datetime.now(UTC)
    payload = {
        "sub": email,
        "ver": version,
        "iat": issued,
        "exp": issued + timedelta(milliseconds=settings.jwt_expiration),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=jwt_algorithm(settings.jwt_secret))


def decode_access_token(token: str) -> AccessClaims | None:
    """Devolve e-mail (`sub`) e versão (`ver`) se assinatura e expiração forem válidas.

    Token sem `ver` (inclusive os emitidos antes do M3) ou com `ver` que não seja inteiro é
    recusado (None).
    """
    secret = get_settings().jwt_secret
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[jwt_algorithm(secret)],  # um só: sem confusão de algoritmo
            options={"require": ["exp", "sub", "ver"]},
        )
    except jwt.PyJWTError:
        return None
    sub, ver = payload.get("sub"), payload.get("ver")
    if not isinstance(sub, str) or not sub:
        return None
    if not isinstance(ver, int) or isinstance(ver, bool):
        return None
    return AccessClaims(sub, ver)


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
