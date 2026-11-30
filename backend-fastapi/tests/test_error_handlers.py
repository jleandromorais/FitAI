import httpx
import pytest
from fastapi import FastAPI

from app.core.error_handlers import register_error_handlers
from app.core.exceptions import AppError, TooManyRequestsError, UnauthorizedError
from app.schemas.auth import RegisterRequest


@pytest.fixture
async def mini_client():
    app = FastAPI()
    register_error_handlers(app)

    @app.post("/echo")
    async def echo(body: RegisterRequest):
        return {"ok": True}

    @app.get("/app-error")
    async def app_error():
        raise AppError("Email já cadastrado.")

    @app.get("/unauthorized")
    async def unauthorized():
        raise UnauthorizedError()

    @app.get("/too-many")
    async def too_many():
        raise TooManyRequestsError()

    @app.get("/too-many-hour")
    async def too_many_hour():
        raise TooManyRequestsError("Cota atingida.", retry_after=3600)

    @app.get("/boom")
    async def boom():
        raise RuntimeError("segredo interno")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        yield c


VALID = {"name": "Ana", "email": "ana@example.com", "password": "123456"}


async def test_valid_body_passes(mini_client):
    assert (await mini_client.post("/echo", json=VALID)).status_code == 200


async def test_validation_error_is_400_with_fields(mini_client):
    r = await mini_client.post("/echo", json={"name": " ", "email": "nao-e-email", "password": "1"})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "Dados inválidos."
    assert set(body["fields"]) == {"name", "email", "password"}
    assert "detail" not in body


async def test_missing_fields(mini_client):
    r = await mini_client.post("/echo", json={})
    assert r.status_code == 400
    assert set(r.json()["fields"]) == {"name", "email", "password"}


async def test_password_over_72_bytes_is_400(mini_client):
    r = await mini_client.post("/echo", json={**VALID, "password": "a" * 73})
    assert r.status_code == 400
    assert "password" in r.json()["fields"]
    # 72 bytes exatos passam; multibyte conta em bytes, não caracteres.
    assert (
        await mini_client.post("/echo", json={**VALID, "password": "a" * 72})
    ).status_code == 200
    r = await mini_client.post("/echo", json={**VALID, "password": "é" * 37})
    assert r.status_code == 400


async def test_malformed_json(mini_client):
    r = await mini_client.post(
        "/echo", content="{nao e json", headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 400
    assert r.json() == {"error": "Corpo da requisição inválido."}


async def test_app_error_is_400(mini_client):
    r = await mini_client.get("/app-error")
    assert r.status_code == 400
    assert r.json() == {"error": "Email já cadastrado."}


async def test_unauthorized_is_401(mini_client):
    r = await mini_client.get("/unauthorized")
    assert r.status_code == 401
    assert r.json() == {"error": "Email ou senha incorretos."}


async def test_too_many_has_retry_after(mini_client):
    r = await mini_client.get("/too-many")
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"
    assert r.json() == {"error": "Muitas tentativas. Aguarde 1 minuto."}


async def test_too_many_retry_after_is_configurable(mini_client):
    r = await mini_client.get("/too-many-hour")
    assert r.status_code == 429
    assert r.headers["retry-after"] == "3600"
    assert r.json() == {"error": "Cota atingida."}


async def test_unhandled_is_500_without_leaking(mini_client):
    r = await mini_client.get("/boom")
    assert r.status_code == 500
    assert r.json() == {"error": "Erro interno. Tente novamente mais tarde."}


async def test_not_found_uses_error_key(mini_client):
    r = await mini_client.get("/nada")
    assert r.status_code == 404
    assert "error" in r.json()
