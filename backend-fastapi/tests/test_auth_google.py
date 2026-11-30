import pytest
from sqlalchemy import select

from app.core import security
from app.core.database import SessionLocal
from app.core.exceptions import AppError
from app.main import app
from app.models.user import User
from app.services import google as google_module
from app.services.google import GoogleTokenVerifier, get_google_verifier


class FakeGoogle:
    def __init__(self):
        self.claims: dict | None = None  # None = token inválido

    async def verify(self, token: str) -> dict:
        if self.claims is None:
            raise AppError("Token do Google inválido.")
        return self.claims


@pytest.fixture
def google():
    fake = FakeGoogle()
    app.dependency_overrides[get_google_verifier] = lambda: fake
    yield fake
    app.dependency_overrides.pop(get_google_verifier, None)


def claims(**over) -> dict:
    base = {"sub": "gid-1", "email": "g@example.com", "email_verified": True, "name": "Gabi"}
    return {**base, **over}


async def all_users() -> list[User]:
    async with SessionLocal() as s:
        return list((await s.execute(select(User))).scalars())


async def post(client, token="id-token"):
    return await client.post("/auth/google", json={"idToken": token})


async def test_google_creates_new_user(client, google):
    google.claims = claims()
    r = await post(client)
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Gabi" and body["email"] == "g@example.com"
    assert security.decode_access_token(body["token"]).email == "g@example.com"
    (user,) = await all_users()
    assert user.google_id == "gid-1" and user.password is None
    assert user.refresh_token == security.hash_token(body["refreshToken"])


async def test_google_invalid_token_is_400(client, google):
    google.claims = None
    r = await post(client)
    assert r.status_code == 400
    assert r.json() == {"error": "Token do Google inválido."}


async def test_google_unverified_email_is_401(client, google):
    google.claims = claims(email_verified=False)
    r = await post(client)
    assert r.status_code == 401
    assert r.json() == {"error": "Email ou senha incorretos."}
    assert await all_users() == []


async def test_google_missing_email_verified_claim_is_401(client, google):
    c = claims()
    del c["email_verified"]
    google.claims = c
    assert (await post(client)).status_code == 401


async def test_google_links_existing_password_account(client, google):
    await client.post(
        "/auth/register", json={"name": "Ana", "email": "g@example.com", "password": "senha123"}
    )
    google.claims = claims()
    r = await post(client)
    assert r.status_code == 200
    (user,) = await all_users()
    assert user.google_id == "gid-1"
    assert user.password is not None  # senha preservada
    assert user.name == "Ana"


async def test_google_divergent_google_id_is_401(client, google):
    async with SessionLocal() as s:
        s.add(User(name="G", email="g@example.com", google_id="outro-gid"))
        await s.commit()
    google.claims = claims(sub="gid-1")
    r = await post(client)
    assert r.status_code == 401
    assert (await all_users())[0].google_id == "outro-gid"


async def test_google_second_login_reuses_user(client, google):
    google.claims = claims()
    await post(client)
    await post(client)
    assert len(await all_users()) == 1


async def test_google_found_by_google_id_even_if_email_changed(client, google):
    google.claims = claims()
    await post(client)
    google.claims = claims(email="novo@example.com")
    r = await post(client)
    assert r.status_code == 200
    assert r.json()["email"] == "g@example.com"


async def test_google_blank_token_is_400_validation(client, google):
    r = await client.post("/auth/google", json={"idToken": ""})
    assert r.status_code == 400
    assert "idToken" in r.json()["fields"]


# --- GoogleTokenVerifier real, sem rede ---


async def test_verifier_refuses_without_client_id(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "google_client_id", "")
    with pytest.raises(AppError):
        await GoogleTokenVerifier().verify("x")


async def test_verifier_maps_library_errors_to_400(monkeypatch):
    def boom(*a, **k):
        raise ValueError("Token expired (detalhe interno)")

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", boom)
    with pytest.raises(AppError) as exc:
        await GoogleTokenVerifier().verify("x")
    assert exc.value.message == "Token do Google inválido."


async def test_verifier_passes_audience(monkeypatch):
    seen = {}

    def ok(token, request, audience):
        seen["audience"] = audience
        return {"sub": "1"}

    monkeypatch.setattr(google_module.id_token, "verify_oauth2_token", ok)
    assert await GoogleTokenVerifier().verify("x") == {"sub": "1"}
    assert seen["audience"] == "test-client-id.apps.googleusercontent.com"
