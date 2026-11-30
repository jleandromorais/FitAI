from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core import security
from app.core.config import get_settings


def test_hash_and_verify_password():
    h = security.hash_password("segredo123")
    assert h.startswith("$2b$")
    assert security.verify_password("segredo123", h)
    assert not security.verify_password("outra-senha", h)


def test_verifies_spring_style_2a_hash():
    # O Spring (BCryptPasswordEncoder) gera prefixo $2a$.
    h = bcrypt.hashpw(b"senha-do-spring", bcrypt.gensalt(rounds=4, prefix=b"2a")).decode()
    assert h.startswith("$2a$")
    assert security.verify_password("senha-do-spring", h)


def test_verify_password_with_garbage_hash_is_false():
    assert not security.verify_password("x", "nao-e-um-hash")


def test_access_token_roundtrip():
    token = security.create_access_token("a@b.com", 3)
    assert security.decode_access_token(token) == security.AccessClaims("a@b.com", 3)
    assert jwt.decode(token, options={"verify_signature": False})["ver"] == 3


def test_access_token_expired():
    old = datetime.now(UTC) - timedelta(days=3)
    token = security.create_access_token("a@b.com", 0, now=old)
    assert security.decode_access_token(token) is None


def _signed(payload: dict) -> str:
    secret = get_settings().jwt_secret
    return jwt.encode(payload, secret, algorithm=security.jwt_algorithm(secret))


def test_jwt_algorithm_follows_key_size_like_spring_and_frontend():
    # Mesma regra do Keys.hmacShaKeyFor (Spring) e do algForKeyLength (frontend/lib/auth-jwt.ts).
    assert security.jwt_algorithm("a" * 32) == "HS256"
    assert security.jwt_algorithm("a" * 47) == "HS256"
    assert security.jwt_algorithm("a" * 48) == "HS384"
    assert security.jwt_algorithm("a" * 63) == "HS384"
    assert security.jwt_algorithm("a" * 64) == "HS512"
    assert security.jwt_algorithm("é" * 32) == "HS512"  # conta bytes UTF-8, não caracteres


def test_access_token_header_uses_key_size_algorithm(monkeypatch):
    for size, alg in ((40, "HS256"), (50, "HS384"), (64, "HS512")):
        monkeypatch.setattr(get_settings(), "jwt_secret", "k" * size)
        token = security.create_access_token("a@b.com", 0)
        assert jwt.get_unverified_header(token)["alg"] == alg
        assert security.decode_access_token(token) == security.AccessClaims("a@b.com", 0)


def test_access_token_with_other_algorithm_is_rejected(monkeypatch):
    # Mesmo segredo, algoritmo diferente do esperado pelo tamanho: recusado (um só algoritmo).
    monkeypatch.setattr(get_settings(), "jwt_secret", "k" * 64)
    exp = datetime.now(UTC) + timedelta(hours=1)
    token = jwt.encode({"sub": "a@b.com", "ver": 0, "exp": exp}, "k" * 64, algorithm="HS256")
    assert security.decode_access_token(token) is None


def test_access_token_without_ver_is_rejected():
    # Formato anterior ao M3 (e o do Spring): assinatura válida, mas sem `ver`.
    exp = datetime.now(UTC) + timedelta(hours=1)
    assert security.decode_access_token(_signed({"sub": "a@b.com", "exp": exp})) is None


def test_access_token_with_non_integer_ver_is_rejected():
    exp = datetime.now(UTC) + timedelta(hours=1)
    for ver in ("0", 1.0, True, None):
        token = _signed({"sub": "a@b.com", "exp": exp, "ver": ver})
        assert security.decode_access_token(token) is None, ver


def test_access_token_wrong_signature():
    token = jwt.encode(
        {"sub": "a@b.com", "ver": 0, "exp": datetime.now(UTC) + timedelta(hours=1)},
        "x" * 40,
        algorithm="HS256",
    )
    assert security.decode_access_token(token) is None


def test_access_token_alg_none_and_garbage_rejected():
    forged = jwt.encode({"sub": "a@b.com"}, key=None, algorithm="none")
    assert security.decode_access_token(forged) is None
    assert security.decode_access_token("abc.def.ghi") is None
    assert security.decode_access_token("") is None


def test_access_token_requires_exp():
    token = _signed({"sub": "a@b.com"})
    assert security.decode_access_token(token) is None


def test_opaque_token_format_and_uniqueness():
    t1, t2 = security.generate_opaque_token(), security.generate_opaque_token()
    assert t1 != t2
    assert len(t1) == 64  # 48 bytes em base64url sem padding
    assert "=" not in t1


def test_hash_token_is_sha256_hex():
    h = security.hash_token("abc")
    assert h == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_refresh_expiry_is_about_seven_days():
    delta = security.refresh_token_expiry() - security.utcnow()
    assert timedelta(days=6, hours=23) < delta <= timedelta(days=7)
