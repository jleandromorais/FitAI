"""Validação das settings: JWT_SECRET (M1), APP_ENV/SendGrid (M2) e DATABASE_URL (Railway)."""

import pytest
from pydantic import ValidationError

from app.core.config import Settings, normalize_database_url

BASE = {"database_url": "postgresql+asyncpg://u:p@localhost/db", "jwt_secret": "x" * 40}


def make(**overrides) -> Settings:
    return Settings(_env_file=None, **(BASE | overrides))


# --- M1: JWT_SECRET ---


@pytest.mark.parametrize(
    "secret",
    [
        "CHANGE_ME_generate_a_long_random_string",  # o placeholder do .env.example
        "change_me_generate_a_long_random_string_lower",
        "  ChangeMe-mais-de-trinta-e-dois-caracteres-aqui",
    ],
)
def test_jwt_secret_placeholder_is_rejected(secret):
    with pytest.raises(ValidationError) as exc:
        make(jwt_secret=secret)
    assert "placeholder" in str(exc.value)


def test_env_example_placeholder_is_rejected():
    from dotenv import dotenv_values

    placeholder = dotenv_values(".env.example")["JWT_SECRET"]
    with pytest.raises(ValidationError):
        make(jwt_secret=placeholder)


def test_jwt_secret_needs_32_bytes():
    with pytest.raises(ValidationError) as exc:
        make(jwt_secret="a" * 31)
    assert "32 bytes" in str(exc.value)
    assert make(jwt_secret="a" * 32).jwt_secret == "a" * 32


def test_jwt_secret_counts_bytes_not_characters():
    # 16 caracteres de 2 bytes = 32 bytes: aceito; 15 = 30 bytes: recusado.
    assert make(jwt_secret="é" * 16)
    with pytest.raises(ValidationError):
        make(jwt_secret="é" * 15)


def test_validation_errors_do_not_echo_secret_values():
    short = "segredo-curto-real"
    with pytest.raises(ValidationError) as exc:
        make(jwt_secret=short)
    assert short not in str(exc.value)
    with pytest.raises(ValidationError) as exc:
        make(app_env="production", database_url="postgresql+asyncpg://u:senha-db@h/db")
    assert "senha-db" not in str(exc.value)


def test_jwt_secret_with_change_in_the_middle_is_fine():
    assert make(jwt_secret="segredo-sem-CHANGE-no-inicio-0123456789")


# --- M2: APP_ENV ---


def test_app_env_defaults_to_development_but_not_explicit(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    s = make()
    assert s.app_env == "development"
    assert s.log_full_reset_link is False


def test_explicit_development_allows_full_reset_link():
    assert make(app_env="development").log_full_reset_link is True
    assert make(app_env="test").log_full_reset_link is False


def test_invalid_app_env_is_rejected():
    with pytest.raises(ValidationError):
        make(app_env="staging")


def test_production_requires_sendgrid_key():
    with pytest.raises(ValidationError) as exc:
        make(app_env="production", sendgrid_api_key="")
    assert "SENDGRID_API_KEY" in str(exc.value)
    with pytest.raises(ValidationError):
        make(app_env="production", sendgrid_api_key="   ")


def test_production_with_sendgrid_key_starts():
    s = make(app_env="production", sendgrid_api_key="SG.fake-test-key")
    assert s.app_env == "production"
    assert s.log_full_reset_link is False


# --- DATABASE_URL (Railway entrega postgresql:// ou postgres://) ---

ASYNC = "postgresql+asyncpg://user:s3nh%40@db.railway.internal:5432/railway"


@pytest.mark.parametrize(
    "raw",
    [
        "postgres://user:s3nh%40@db.railway.internal:5432/railway",
        "postgresql://user:s3nh%40@db.railway.internal:5432/railway",
        ASYNC,
        f"  {ASYNC}\n",
    ],
)
def test_database_url_is_normalized_to_asyncpg(raw):
    assert normalize_database_url(raw) == ASYNC
    assert make(database_url=raw).database_url == ASYNC


def test_database_url_keeps_query_and_rest_intact():
    raw = "postgresql://u:p@h:1/db?ssl=require"
    assert make(database_url=raw).database_url == "postgresql+asyncpg://u:p@h:1/db?ssl=require"


def test_database_url_only_scheme_is_replaced():
    # "postgres://" dentro do resto da URL (ex.: na senha) não é tocado.
    raw = "postgres://u:postgres%3A%2F%2Fx@h/db"
    assert normalize_database_url(raw) == "postgresql+asyncpg://u:postgres%3A%2F%2Fx@h/db"


@pytest.mark.parametrize(
    "raw",
    [
        "mysql://u:senha-secreta@h/db",
        "postgresql+psycopg://u:senha-secreta@h/db",
        "u:senha-secreta@h/db",
        "u:senha-secreta://h/db",
    ],
)
def test_unsupported_database_url_is_rejected_without_echoing_password(raw):
    with pytest.raises(ValueError) as direct:
        normalize_database_url(raw)
    assert "senha-secreta" not in str(direct.value)
    with pytest.raises(ValidationError) as exc:
        make(database_url=raw)
    assert "senha-secreta" not in str(exc.value)
    assert "DATABASE_URL" in str(exc.value)


@pytest.mark.parametrize("var", ["ALEMBIC_DATABASE_URL", "DATABASE_URL"])
def test_alembic_accepts_plain_postgresql_url(var):
    # Roda o alembic de verdade contra o banco de teste com a URL no formato do Railway
    # (`postgresql://`), pelos dois caminhos do env.py. A saída não é impressa (tem a URL).
    import os
    import subprocess
    import sys

    plain = "postgresql://" + os.environ["DATABASE_URL"].split("://", 1)[1]
    env = {k: v for k, v in os.environ.items() if k != "ALEMBIC_DATABASE_URL"}
    env[var] = plain
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "current"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, "alembic current falhou com postgresql://"
