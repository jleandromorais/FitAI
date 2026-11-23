"""Testes rodam contra um Postgres real (o do docker-compose da raiz).

Requer TEST_DATABASE_URL no ambiente ou no .env (banco `fitai_fastapi_test`).
O schema é recriado do zero (downgrade/upgrade) uma vez por sessão de testes.
"""

import os

import pytest
from alembic import command
from alembic.config import Config
from dotenv import dotenv_values

_env = dotenv_values(".env")
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or _env.get("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    pytest.exit("Defina TEST_DATABASE_URL (veja .env.example)", returncode=2)

# Tem que vir antes de importar app.*: o engine lê DATABASE_URL na importação.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["ALEMBIC_DATABASE_URL"] = TEST_DATABASE_URL
# Valores fixos de teste (nunca segredos reais). Têm prioridade sobre o .env.
os.environ["JWT_SECRET"] = "test-only-secret-test-only-secret-0123456789"
os.environ["JWT_EXPIRATION"] = "86400000"
os.environ["JWT_REFRESH_EXPIRATION"] = "604800000"
os.environ["GOOGLE_CLIENT_ID"] = "test-client-id.apps.googleusercontent.com"
os.environ["SENDGRID_API_KEY"] = ""
os.environ["SENDGRID_FROM"] = "no-reply@test.local"
os.environ["FRONTEND_URL"] = "http://frontend.test"
os.environ["TRUST_PROXY_HEADERS"] = "false"


@pytest.fixture(scope="session", autouse=True)
def migrated_schema():
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.core.rate_limit import limiter

    limiter.reset()
    yield


@pytest.fixture(autouse=True)
async def _clean_users(migrated_schema):
    """Limpa os usuários antes de cada teste para não haver colisão de e-mails."""
    from sqlalchemy import text

    from app.core.database import engine

    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE TABLE users RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture(autouse=True)
async def _dispose_engine_after_test():
    # Cada teste roda em um event loop próprio (scope=function); conexões do pool
    # abertas num loop não podem ser reutilizadas em outro.
    yield
    from app.core.database import engine

    await engine.dispose()


@pytest.fixture
async def client():
    import httpx

    from app.core.database import engine
    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    await engine.dispose()


@pytest.fixture
def make_user(client):
    """Registra um usuário via /auth/register e devolve os headers Bearer."""

    async def _make(email: str = "ana@example.com", name: str = "Ana") -> dict:
        r = await client.post(
            "/auth/register", json={"name": name, "email": email, "password": "senha123"}
        )
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    return _make
