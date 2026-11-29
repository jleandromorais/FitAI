from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import Depends
from sqlalchemy import select, update

from app.api.deps import get_current_user
from app.core import security
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.user import User

REG = {"name": "Ana", "email": "ana@example.com", "password": "senha123"}


async def db_user() -> User:
    async with SessionLocal() as s:
        return (await s.execute(select(User).where(User.email == REG["email"]))).scalar_one()


async def test_refresh_ok_rotates_both_tokens(client):
    first = (await client.post("/auth/register", json=REG)).json()
    r = await client.post("/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert r.status_code == 200
    new = r.json()
    assert new["refreshToken"] != first["refreshToken"]
    assert security.decode_access_token(new["token"]).email == REG["email"]
    assert (await db_user()).refresh_token == security.hash_token(new["refreshToken"])

    # O refresh antigo não vale mais.
    again = await client.post("/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert again.status_code == 401
    assert again.json() == {"error": "Email ou senha incorretos."}


async def test_refresh_unknown_token(client):
    r = await client.post("/auth/refresh", json={"refreshToken": "nao-existe"})
    assert r.status_code == 401
    assert r.json() == {"error": "Email ou senha incorretos."}


async def test_refresh_expired_clears_token(client):
    first = (await client.post("/auth/register", json=REG)).json()
    async with SessionLocal() as s:
        await s.execute(
            update(User).values(refresh_token_expiry=security.utcnow() - timedelta(seconds=1))
        )
        await s.commit()
    r = await client.post("/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert r.status_code == 401
    user = await db_user()
    assert user.refresh_token is None and user.refresh_token_expiry is None


async def test_refresh_validation(client):
    r = await client.post("/auth/refresh", json={"refreshToken": ""})
    assert r.status_code == 400
    assert "refreshToken" in r.json()["fields"]


# --- get_current_user ---


@pytest.fixture
def protected():
    async def whoami(user: User = Depends(get_current_user)):
        return {"email": user.email}

    app.add_api_route("/_test/whoami", whoami, methods=["GET"])
    yield
    app.router.routes = [r for r in app.router.routes if getattr(r, "path", "") != "/_test/whoami"]


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def test_current_user_valid_token(client, protected):
    tokens = (await client.post("/auth/register", json=REG)).json()
    r = await client.get("/_test/whoami", headers=bearer(tokens["token"]))
    assert r.status_code == 200
    assert r.json() == {"email": REG["email"]}


async def test_current_user_missing_token_is_401(client, protected):
    r = await client.get("/_test/whoami")
    assert r.status_code == 401
    assert "error" in r.json()


async def test_current_user_malformed_token_is_401(client, protected):
    r = await client.get("/_test/whoami", headers=bearer("lixo.lixo.lixo"))
    assert r.status_code == 401


async def test_current_user_non_bearer_scheme_is_401(client, protected):
    r = await client.get("/_test/whoami", headers={"Authorization": "Basic abc"})
    assert r.status_code == 401


async def test_current_user_expired_token_is_401(client, protected):
    await client.post("/auth/register", json=REG)
    old = security.create_access_token(REG["email"], 0, now=datetime.now(UTC) - timedelta(days=2))
    r = await client.get("/_test/whoami", headers=bearer(old))
    assert r.status_code == 401


async def test_current_user_wrong_signature_is_401(client, protected):
    await client.post("/auth/register", json=REG)
    forged = jwt.encode(
        {"sub": REG["email"], "exp": datetime.now(UTC) + timedelta(hours=1)},
        "y" * 40,
        algorithm="HS256",
    )
    assert get_settings().jwt_secret != "y" * 40
    r = await client.get("/_test/whoami", headers=bearer(forged))
    assert r.status_code == 401


async def test_current_user_deleted_user_is_401(client, protected):
    tokens = (await client.post("/auth/register", json=REG)).json()
    async with SessionLocal() as s:
        user = (await s.execute(select(User))).scalar_one()
        await s.delete(user)
        await s.commit()
    r = await client.get("/_test/whoami", headers=bearer(tokens["token"]))
    assert r.status_code == 401
