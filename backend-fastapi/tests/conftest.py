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
# APP_ENV=test: sem SendGrid o link de reset sai mascarado no log (M2).
os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET"] = "test-only-secret-test-only-secret-0123456789"
os.environ["JWT_EXPIRATION"] = "86400000"
os.environ["JWT_REFRESH_EXPIRATION"] = "604800000"
os.environ["GOOGLE_CLIENT_ID"] = "test-client-id.apps.googleusercontent.com"
os.environ["SENDGRID_API_KEY"] = ""
os.environ["SENDGRID_FROM"] = "no-reply@test.local"
os.environ["FRONTEND_URL"] = "http://frontend.test"
os.environ["TRUST_PROXY_HEADERS"] = "false"
# A suíte padrão nunca fala com um broker (D18); o teste com Redpanda é opcional e marcado
# `integration`. Ele só roda se KAFKA_BOOTSTRAP_SERVERS vier do ambiente do processo (não do
# .env), por isso o valor original é guardado antes de ser zerado para o resto da suíte.
INTEGRATION_KAFKA_BOOTSTRAP = os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "").strip()
os.environ["KAFKA_BOOTSTRAP_SERVERS"] = ""
os.environ["KAFKA_SASL_USERNAME"] = ""
os.environ["KAFKA_SASL_PASSWORD"] = ""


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
    """Limpa os usuários antes de cada teste para não haver colisão de e-mails.

    `DELETE` em vez de `TRUNCATE ... CASCADE`: o TRUNCATE recria os arquivos das 10 tabelas e
    dos índices a cada teste (~0,2 s no Postgres do Docker no Windows, contra ~0,02 s do DELETE
    com tabelas quase vazias). Todas as FKs têm ON DELETE CASCADE a partir de `users`, então o
    efeito é o mesmo; as sequências são reiniciadas para manter o RESTART IDENTITY.
    """
    from sqlalchemy import text

    from app.core.database import engine

    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM users"))
        await conn.execute(
            text(
                "SELECT setval(c.oid, 1, false) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind = 'S' AND n.nspname = 'public'"
            )
        )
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
def kafka_bootstrap() -> str:
    """Endereço do broker para os testes `integration`; pula se não houver."""
    if not INTEGRATION_KAFKA_BOOTSTRAP:
        pytest.skip("KAFKA_BOOTSTRAP_SERVERS não definido no ambiente (teste com Redpanda)")
    return INTEGRATION_KAFKA_BOOTSTRAP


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
