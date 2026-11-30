"""M3: `token_version` no JWT (`ver`), reset de senha invalidando o access token e logout."""

from datetime import UTC, datetime, timedelta

import jwt
import pytest
from sqlalchemy import select, update

from app.core import security
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.user import User
from app.services.email import get_email_service

REG = {"name": "Ana", "email": "ana@example.com", "password": "senha123"}
INVALID = {"error": "Token inválido ou expirado."}


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def db_user(email: str = REG["email"]) -> User:
    async with SessionLocal() as s:
        return (await s.execute(select(User).where(User.email == email))).scalar_one()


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


async def test_new_user_starts_at_version_zero_and_token_carries_it(client):
    tokens = (await client.post("/auth/register", json=REG)).json()
    assert (await db_user()).token_version == 0
    assert security.decode_access_token(tokens["token"]) == security.AccessClaims(REG["email"], 0)


async def test_reset_password_invalidates_old_access_token(client, fake_email):
    tokens = (await client.post("/auth/register", json=REG)).json()
    assert (await client.get("/workouts", headers=bearer(tokens["token"]))).status_code == 200

    await client.post("/auth/forgot-password", json={"email": REG["email"]})
    reset = fake_email.sent[-1][1]
    r = await client.post("/auth/reset-password", json={"token": reset, "newPassword": "nova-123"})
    assert r.status_code == 200
    assert (await db_user()).token_version == 1

    old = await client.get("/workouts", headers=bearer(tokens["token"]))
    assert old.status_code == 401
    assert old.json() == INVALID

    # O login com a senha nova emite token com a versão nova, que funciona.
    login = await client.post("/auth/login", json={"email": REG["email"], "password": "nova-123"})
    new_token = login.json()["token"]
    assert security.decode_access_token(new_token).version == 1
    assert (await client.get("/workouts", headers=bearer(new_token))).status_code == 200


async def test_forgot_password_alone_does_not_invalidate(client, fake_email):
    tokens = (await client.post("/auth/register", json=REG)).json()
    await client.post("/auth/forgot-password", json={"email": REG["email"]})
    assert (await client.get("/workouts", headers=bearer(tokens["token"]))).status_code == 200
    assert (await db_user()).token_version == 0


async def test_logout_invalidates_access_and_refresh(client):
    tokens = (await client.post("/auth/register", json=REG)).json()

    r = await client.post("/auth/logout", headers=bearer(tokens["token"]))
    assert r.status_code == 204
    assert r.content == b""

    user = await db_user()
    assert user.token_version == 1
    assert user.refresh_token is None and user.refresh_token_expiry is None

    old_access = await client.get("/workouts", headers=bearer(tokens["token"]))
    assert old_access.status_code == 401 and old_access.json() == INVALID
    old_refresh = await client.post("/auth/refresh", json={"refreshToken": tokens["refreshToken"]})
    assert old_refresh.status_code == 401
    assert old_refresh.json() == {"error": "Email ou senha incorretos."}

    # Logout de novo com o mesmo token: já não vale.
    again = await client.post("/auth/logout", headers=bearer(tokens["token"]))
    assert again.status_code == 401 and again.json() == INVALID


async def test_logout_invalidates_every_token_of_the_user(client):
    first = (await client.post("/auth/register", json=REG)).json()
    second = (
        await client.post("/auth/login", json={"email": REG["email"], "password": REG["password"]})
    ).json()
    assert (await client.post("/auth/logout", headers=bearer(second["token"]))).status_code == 204
    for token in (first["token"], second["token"]):
        assert (await client.get("/workouts", headers=bearer(token))).status_code == 401


async def test_login_after_logout_works(client):
    tokens = (await client.post("/auth/register", json=REG)).json()
    await client.post("/auth/logout", headers=bearer(tokens["token"]))
    login = await client.post(
        "/auth/login", json={"email": REG["email"], "password": REG["password"]}
    )
    assert login.status_code == 200
    body = login.json()
    assert security.decode_access_token(body["token"]).version == 1
    assert (await client.get("/workouts", headers=bearer(body["token"]))).status_code == 200
    refreshed = await client.post("/auth/refresh", json={"refreshToken": body["refreshToken"]})
    assert refreshed.status_code == 200
    assert security.decode_access_token(refreshed.json()["token"]).version == 1


async def test_logout_does_not_affect_other_users(client, make_user):
    ana = (await client.post("/auth/register", json=REG)).json()
    bia = await make_user("bia@example.com", "Bia")
    assert (await client.post("/auth/logout", headers=bearer(ana["token"]))).status_code == 204
    assert (await client.get("/workouts", headers=bia)).status_code == 200
    assert (await db_user("bia@example.com")).token_version == 0


async def test_logout_without_token_is_401(client):
    r = await client.post("/auth/logout")
    assert r.status_code == 401
    assert r.json() == {"error": "Não autenticado."}


async def test_token_without_ver_is_rejected(client):
    await client.post("/auth/register", json=REG)
    legacy = jwt.encode(
        {"sub": REG["email"], "exp": datetime.now(UTC) + timedelta(hours=1)},
        get_settings().jwt_secret,
        algorithm=security.jwt_algorithm(get_settings().jwt_secret),
    )
    r = await client.get("/workouts", headers=bearer(legacy))
    assert r.status_code == 401
    assert r.json() == INVALID


async def test_token_with_other_version_is_rejected(client):
    await client.post("/auth/register", json=REG)
    # Versão à frente do banco também não vale (só a igualdade é aceita).
    ahead = security.create_access_token(REG["email"], 5)
    r = await client.get("/workouts", headers=bearer(ahead))
    assert r.status_code == 401 and r.json() == INVALID

    async with SessionLocal() as s:
        await s.execute(update(User).values(token_version=5))
        await s.commit()
    assert (await client.get("/workouts", headers=bearer(ahead))).status_code == 200
