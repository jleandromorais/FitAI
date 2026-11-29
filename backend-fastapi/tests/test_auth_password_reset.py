import json
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update

from app.core import security
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.user import User
from app.services import email as email_module
from app.services.email import EmailService, get_email_service

REG = {"name": "Ana", "email": "ana@example.com", "password": "senha123"}
FORGOT_MSG = {"message": "Se o email existir, enviaremos um link de redefinição."}


class FakeEmail:
    def __init__(self):
        self.sent: list[tuple[str, str]] = []

    async def send_password_reset(self, to: str, token: str) -> None:
        self.sent.append((to, token))


@pytest.fixture
def fake_email():
    fake = FakeEmail()
    app.dependency_overrides[get_email_service] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_email_service, None)


async def db_user(email: str = REG["email"]) -> User:
    async with SessionLocal() as s:
        return (await s.execute(select(User).where(User.email == email))).scalar_one()


async def test_forgot_existing_email_stores_hash_and_sends_raw_token(client, fake_email):
    await client.post("/auth/register", json=REG)
    r = await client.post("/auth/forgot-password", json={"email": REG["email"]})
    assert r.status_code == 200 and r.json() == FORGOT_MSG

    assert len(fake_email.sent) == 1
    to, token = fake_email.sent[0]
    assert to == REG["email"]
    user = await db_user()
    assert user.reset_token == security.hash_token(token) != token
    delta = user.reset_token_expiry - security.utcnow()
    assert timedelta(minutes=29) < delta <= timedelta(minutes=30)


async def test_forgot_unknown_email_same_response_no_email(client, fake_email):
    r = await client.post("/auth/forgot-password", json={"email": "ninguem@example.com"})
    assert r.status_code == 200 and r.json() == FORGOT_MSG
    assert fake_email.sent == []


async def test_forgot_google_only_account_gets_no_email(client, fake_email):
    async with SessionLocal() as s:
        s.add(User(name="G", email="g@example.com", google_id="gid"))
        await s.commit()
    r = await client.post("/auth/forgot-password", json={"email": "g@example.com"})
    assert r.status_code == 200 and r.json() == FORGOT_MSG
    assert fake_email.sent == []
    assert (await db_user("g@example.com")).reset_token is None


async def test_forgot_validation(client):
    r = await client.post("/auth/forgot-password", json={"email": "invalido"})
    assert r.status_code == 400
    assert "email" in r.json()["fields"]


async def _request_token(client, fake_email) -> str:
    await client.post("/auth/forgot-password", json={"email": REG["email"]})
    return fake_email.sent[-1][1]


async def test_reset_ok_changes_password_and_invalidates_refresh(client, fake_email):
    tokens = (await client.post("/auth/register", json=REG)).json()
    token = await _request_token(client, fake_email)

    r = await client.post(
        "/auth/reset-password", json={"token": token, "newPassword": "nova-senha"}
    )
    assert r.status_code == 200
    assert r.json() == {"message": "Senha redefinida com sucesso."}

    user = await db_user()
    assert user.reset_token is None and user.reset_token_expiry is None
    assert user.refresh_token is None and user.refresh_token_expiry is None

    # Refresh antigo morreu; senha antiga morreu; a nova funciona.
    old_refresh = await client.post("/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert old_refresh.status_code == 401
    old = await client.post(
        "/auth/login", json={"email": REG["email"], "password": REG["password"]}
    )
    assert old.status_code == 401
    new = await client.post("/auth/login", json={"email": REG["email"], "password": "nova-senha"})
    assert new.status_code == 200


async def test_reset_token_is_single_use(client, fake_email):
    await client.post("/auth/register", json=REG)
    token = await _request_token(client, fake_email)
    body = {"token": token, "newPassword": "nova-senha"}
    assert (await client.post("/auth/reset-password", json=body)).status_code == 200
    again = await client.post("/auth/reset-password", json=body)
    assert again.status_code == 400
    assert again.json() == {"error": "Token inválido."}


async def test_reset_invalid_token(client):
    r = await client.post("/auth/reset-password", json={"token": "x", "newPassword": "nova-senha"})
    assert r.status_code == 400
    assert r.json() == {"error": "Token inválido."}


async def test_reset_expired_token_is_cleared(client, fake_email):
    await client.post("/auth/register", json=REG)
    token = await _request_token(client, fake_email)
    async with SessionLocal() as s:
        await s.execute(
            update(User).values(reset_token_expiry=security.utcnow() - timedelta(seconds=1))
        )
        await s.commit()
    r = await client.post(
        "/auth/reset-password", json={"token": token, "newPassword": "nova-senha"}
    )
    assert r.status_code == 400
    assert r.json() == {"error": "Token expirado. Solicite um novo link."}
    assert (await db_user()).reset_token is None


async def test_reset_validation_short_and_long_password(client):
    short = await client.post("/auth/reset-password", json={"token": "t", "newPassword": "123"})
    assert short.status_code == 400 and "newPassword" in short.json()["fields"]
    long = await client.post("/auth/reset-password", json={"token": "t", "newPassword": "a" * 73})
    assert long.status_code == 400 and "newPassword" in long.json()["fields"]


# --- EmailService (SendGrid mockado) ---


@pytest.fixture
def sendgrid(monkeypatch):
    """Substitui o httpx.AsyncClient do módulo por um com MockTransport."""
    calls: list[httpx.Request] = []
    state = {"status": 202, "raise": False}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if state["raise"]:
            raise httpx.ConnectError("sem rede")
        return httpx.Response(state["status"], text="resposta")

    real = httpx.AsyncClient

    def factory(*args, **kwargs):
        return real(*args, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(email_module.httpx, "AsyncClient", factory)
    settings = get_settings()
    monkeypatch.setattr(settings, "sendgrid_api_key", "SG.fake-test-key")
    return calls, state


async def test_email_service_posts_to_sendgrid(sendgrid):
    calls, _ = sendgrid
    await EmailService().send_password_reset("ana@example.com", "TOK123")
    assert len(calls) == 1
    req = calls[0]
    assert str(req.url) == "https://api.sendgrid.com/v3/mail/send"
    assert req.headers["authorization"] == "Bearer SG.fake-test-key"
    payload = json.loads(req.content)
    assert payload["personalizations"][0]["to"] == [{"email": "ana@example.com"}]
    assert payload["from"] == {"email": "no-reply@test.local"}
    assert "http://frontend.test/reset-senha?token=TOK123" in payload["content"][0]["value"]


async def test_email_service_swallows_errors(sendgrid):
    _, state = sendgrid
    state["status"] = 500
    await EmailService().send_password_reset("a@example.com", "T")  # não levanta
    state["raise"] = True
    await EmailService().send_password_reset("a@example.com", "T")  # não levanta


RAW_TOKEN = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"


def _settings_with(**overrides) -> Settings:
    base = {
        "database_url": "postgresql+asyncpg://u:p@localhost/db",
        "jwt_secret": "x" * 40,
        "frontend_url": "http://frontend.test",
        "sendgrid_api_key": "",
    }
    return Settings(_env_file=None, **(base | overrides))


async def test_email_service_without_sendgrid_masks_token_and_skips_http(monkeypatch, caplog):
    # A suíte roda com APP_ENV=test (conftest): o token não pode aparecer inteiro (M2).
    assert get_settings().app_env == "test"
    called = []
    monkeypatch.setattr(email_module.httpx, "AsyncClient", lambda *a, **k: called.append(1))
    with caplog.at_level("WARNING", logger="app.services.email"):
        await EmailService().send_password_reset("a@example.com", RAW_TOKEN)
    assert called == []
    assert "http://frontend.test/reset-senha?token=AbCdEf..." in caplog.text
    assert RAW_TOKEN not in caplog.text
    assert RAW_TOKEN[6:] not in caplog.text


async def test_email_service_implicit_development_still_masks(monkeypatch, caplog):
    # APP_ENV ausente: o padrão é development, mas o link inteiro exige o valor explícito.
    monkeypatch.delenv("APP_ENV", raising=False)
    implicit = _settings_with()
    assert implicit.app_env == "development"
    monkeypatch.setattr(email_module, "get_settings", lambda: implicit)
    with caplog.at_level("WARNING", logger="app.services.email"):
        await EmailService().send_password_reset("a@example.com", RAW_TOKEN)
    assert RAW_TOKEN not in caplog.text
    assert "token=AbCdEf..." in caplog.text


async def test_email_service_explicit_development_logs_full_link(monkeypatch, caplog):
    explicit = _settings_with(app_env="development")
    monkeypatch.setattr(email_module, "get_settings", lambda: explicit)
    with caplog.at_level("WARNING", logger="app.services.email"):
        await EmailService().send_password_reset("a@example.com", RAW_TOKEN)
    assert f"http://frontend.test/reset-senha?token={RAW_TOKEN}" in caplog.text


async def test_email_service_with_sendgrid_never_logs_token(sendgrid, caplog):
    with caplog.at_level("DEBUG", logger="app.services.email"):
        await EmailService().send_password_reset("a@example.com", RAW_TOKEN)
    assert RAW_TOKEN not in caplog.text


def test_mask_token():
    assert email_module.mask_token("123456789") == "123456..."
    assert email_module.mask_token("abc") == "abc..."
