import asyncio
import logging

import bcrypt
from sqlalchemy import select, update

from app.core import security
from app.core.database import SessionLocal
from app.models.user import User

REG = {"name": "Ana", "email": "ana@example.com", "password": "senha123"}


async def get_user(email: str) -> User | None:
    async with SessionLocal() as s:
        return (await s.execute(select(User).where(User.email == email))).scalar_one_or_none()


async def test_register_ok(client):
    r = await client.post("/auth/register", json=REG)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"token", "refreshToken", "name", "email"}
    assert body["name"] == "Ana" and body["email"] == "ana@example.com"
    assert security.decode_access_token(body["token"]).email == "ana@example.com"

    user = await get_user("ana@example.com")
    assert user.password.startswith("$2") and user.password != REG["password"]
    # Só o hash do refresh é persistido.
    assert user.refresh_token == security.hash_token(body["refreshToken"])
    assert user.refresh_token != body["refreshToken"]
    assert user.refresh_token_expiry > security.utcnow()


async def test_register_duplicate_email(client):
    assert (await client.post("/auth/register", json=REG)).status_code == 200
    r = await client.post("/auth/register", json=REG)
    assert r.status_code == 400
    assert r.json() == {"error": "Email já cadastrado."}


async def test_register_concurrent_duplicates_one_wins(client):
    results = await asyncio.gather(*[client.post("/auth/register", json=REG) for _ in range(5)])
    codes = sorted(r.status_code for r in results)
    assert codes.count(200) == 1
    assert codes.count(400) == 4
    assert all(
        r.json() == {"error": "Email já cadastrado."} for r in results if r.status_code == 400
    )


async def test_register_validation(client):
    r = await client.post("/auth/register", json={"name": "", "email": "x", "password": "123"})
    assert r.status_code == 400
    assert r.json()["error"] == "Dados inválidos."
    assert set(r.json()["fields"]) == {"name", "email", "password"}


async def test_register_password_too_long_is_400(client):
    r = await client.post("/auth/register", json={**REG, "password": "a" * 73})
    assert r.status_code == 400
    assert "password" in r.json()["fields"]


async def test_login_ok(client):
    await client.post("/auth/register", json=REG)
    r = await client.post("/auth/login", json={"email": REG["email"], "password": REG["password"]})
    assert r.status_code == 200
    assert security.decode_access_token(r.json()["token"]).email == REG["email"]


async def test_login_wrong_password_and_unknown_email_are_identical(client):
    await client.post("/auth/register", json=REG)
    wrong = await client.post("/auth/login", json={"email": REG["email"], "password": "errada!"})
    unknown = await client.post(
        "/auth/login", json={"email": "no@example.com", "password": "x1x1x1"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"error": "Email ou senha incorretos."}


async def test_login_google_only_account_runs_bcrypt_and_fails(client):
    async with SessionLocal() as s:
        s.add(User(name="G", email="g@example.com", google_id="gid-1"))
        await s.commit()
    r = await client.post("/auth/login", json={"email": "g@example.com", "password": "qualquer"})
    assert r.status_code == 401


async def test_login_accepts_spring_2a_hash(client):
    h = bcrypt.hashpw(b"senha-spring", bcrypt.gensalt(rounds=10, prefix=b"2a")).decode()
    async with SessionLocal() as s:
        s.add(User(name="S", email="s@example.com", password=h))
        await s.commit()
    r = await client.post(
        "/auth/login", json={"email": "s@example.com", "password": "senha-spring"}
    )
    assert r.status_code == 200


async def test_login_overlong_password_is_401_not_500(client):
    await client.post("/auth/register", json=REG)
    r = await client.post("/auth/login", json={"email": REG["email"], "password": "a" * 200})
    assert r.status_code == 401


async def test_login_rotates_refresh_token(client):
    first = (await client.post("/auth/register", json=REG)).json()
    second = (
        await client.post("/auth/login", json={"email": REG["email"], "password": REG["password"]})
    ).json()
    assert first["refreshToken"] != second["refreshToken"]
    user = await get_user(REG["email"])
    assert user.refresh_token == security.hash_token(second["refreshToken"])


async def test_audit_events_are_logged(client, caplog):
    with caplog.at_level(logging.INFO, logger="fitai.audit"):
        await client.post("/auth/register", json=REG)
        await client.post("/auth/login", json={"email": REG["email"], "password": REG["password"]})
    text = caplog.text
    assert "user.registered" in text and "user.login" in text and "password" in text


async def test_expiry_helper_unused_but_column_is_naive(client):
    # Garante que o update direto de expiração (usado por outros testes) funciona.
    await client.post("/auth/register", json=REG)
    async with SessionLocal() as s:
        await s.execute(
            update(User).values(refresh_token_expiry=security.utcnow()).where(User.id > 0)
        )
        await s.commit()
    assert (await get_user(REG["email"])).refresh_token_expiry is not None
