import pytest

from app.core import rate_limit
from app.core.config import get_settings
from app.core.rate_limit import MAX_REQUESTS, RateLimiter, limiter

BAD_LOGIN = {"email": "x@example.com", "password": "errada1"}


async def hammer(client, n, headers=None, path="/auth/login", body=BAD_LOGIN):
    return [(await client.post(path, json=body, headers=headers)).status_code for _ in range(n)]


async def test_eleventh_request_is_429(client):
    codes = await hammer(client, MAX_REQUESTS)
    assert set(codes) == {401}
    r = await client.post("/auth/login", json=BAD_LOGIN)
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"
    assert r.json() == {"error": "Muitas tentativas. Aguarde 1 minuto."}


async def test_non_auth_routes_are_not_limited(client):
    codes = [(await client.get("/health")).status_code for _ in range(MAX_REQUESTS + 5)]
    assert set(codes) == {200}


async def test_window_resets_after_60_seconds(client, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limiter, "clock", lambda: now[0])
    limiter.reset()
    await hammer(client, MAX_REQUESTS)
    assert (await client.post("/auth/login", json=BAD_LOGIN)).status_code == 429
    now[0] += 59
    assert (await client.post("/auth/login", json=BAD_LOGIN)).status_code == 429
    now[0] += 1
    assert (await client.post("/auth/login", json=BAD_LOGIN)).status_code == 401


async def test_validation_errors_also_count(client):
    codes = await hammer(client, MAX_REQUESTS + 1, body={})
    assert codes[:MAX_REQUESTS] == [400] * MAX_REQUESTS
    assert codes[-1] == 429


async def test_429_carries_cors_headers(client):
    await hammer(client, MAX_REQUESTS)
    r = await client.post(
        "/auth/login", json=BAD_LOGIN, headers={"Origin": "http://localhost:3000"}
    )
    assert r.status_code == 429
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


async def test_forwarded_header_ignored_by_default(client):
    # Sem TRUST_PROXY_HEADERS, mudar o X-Forwarded-For não burla o limite.
    for i in range(MAX_REQUESTS):
        await client.post("/auth/login", json=BAD_LOGIN, headers={"X-Forwarded-For": f"1.1.1.{i}"})
    r = await client.post("/auth/login", json=BAD_LOGIN, headers={"X-Forwarded-For": "9.9.9.9"})
    assert r.status_code == 429


async def test_forwarded_header_used_when_trusted(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "trust_proxy_headers", True)
    # Último valor da lista (o que o proxy confiável anexou) é a chave.
    h = {"X-Forwarded-For": "6.6.6.6, 1.1.1.1"}
    await hammer(client, MAX_REQUESTS, headers=h)
    assert (await client.post("/auth/login", json=BAD_LOGIN, headers=h)).status_code == 429
    other = {"X-Forwarded-For": "6.6.6.6, 2.2.2.2"}
    assert (await client.post("/auth/login", json=BAD_LOGIN, headers=other)).status_code == 401


def test_limiter_unit_and_cleanup():
    now = [0.0]
    rl = RateLimiter(clock=lambda: now[0])
    assert all(rl.hit("a") for _ in range(MAX_REQUESTS))
    assert not rl.hit("a")
    assert rl.hit("b")  # IPs independentes
    now[0] = 400  # passou do intervalo de limpeza e da janela
    assert rl.hit("c")
    assert set(rl.buckets) == {"c"}


@pytest.fixture(autouse=True)
def _restore_clock():
    original = rate_limit.limiter.clock
    yield
    rate_limit.limiter.clock = original
