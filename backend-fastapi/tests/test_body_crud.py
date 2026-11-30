"""CRUDs de medidas, fotos e metas (Postgres real, usuários criados via /auth/register)."""

from datetime import datetime, time, timedelta

import pytest

from app.core.clock import today_utc

TODAY = today_utc()
FUTURE = (TODAY + timedelta(days=3)).isoformat()


def day(offset: int) -> str:
    return (TODAY - timedelta(days=offset)).isoformat()


def meas(weight=80, at=None, **extra):
    return {"weightKg": weight, "measuredAt": at or day(0), **extra}


def photo(group="Peitoral", at=None, url="https://img.test/a.jpg"):
    return {"muscleGroup": group, "photoUrl": url, "capturedAt": at or day(0)}


# --- autenticação ---


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/body-measurements"),
        ("POST", "/body-measurements"),
        ("DELETE", "/body-measurements/1"),
        ("GET", "/body-photos"),
        ("POST", "/body-photos"),
        ("DELETE", "/body-photos/1"),
        ("GET", "/body-weight-goals"),
        ("POST", "/body-weight-goals"),
        ("DELETE", "/body-weight-goals/1"),
    ],
)
async def test_routes_require_authentication(client, method, path):
    r = await client.request(method, path, json={} if method == "POST" else None)
    assert r.status_code == 401
    assert "error" in r.json()


# --- medidas ---


async def test_measurement_create_returns_201_with_nulls_present(client, make_user):
    h = await make_user()
    r = await client.post("/body-measurements", json=meas(78.4), headers=h)
    assert r.status_code == 201
    body = r.json()
    assert body["id"] > 0
    assert {k: v for k, v in body.items() if k != "id"} == {
        "measuredAt": day(0),
        "weightKg": 78.4,
        "heightCm": None,
        "bodyFatPct": None,
        "note": None,
    }


async def test_measurement_note_trim_and_blank_to_null(client, make_user):
    h = await make_user()
    r = await client.post("/body-measurements", json=meas(note="  em jejum  "), headers=h)
    assert r.json()["note"] == "em jejum"
    r = await client.post("/body-measurements", json=meas(note="   "), headers=h)
    assert r.json()["note"] is None


async def test_measurement_list_ordered_by_date_desc(client, make_user):
    h = await make_user()
    for offset, w in [(5, 80), (0, 78), (10, 82)]:
        await client.post("/body-measurements", json=meas(w, day(offset)), headers=h)
    r = await client.get("/body-measurements", headers=h)
    assert r.status_code == 200
    assert [m["measuredAt"] for m in r.json()] == [day(0), day(5), day(10)]


async def test_measurement_validation_returns_400_with_fields(client, make_user):
    h = await make_user()
    r = await client.post(
        "/body-measurements",
        json={"weightKg": 10, "heightCm": 300, "bodyFatPct": 90, "measuredAt": FUTURE},
        headers=h,
    )
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "Dados inválidos."
    assert set(body["fields"]) == {"weightKg", "heightCm", "bodyFatPct", "measuredAt"}
    r = await client.post("/body-measurements", json={}, headers=h)
    assert set(r.json()["fields"]) == {"weightKg", "measuredAt"}


async def test_measurement_delete_and_404(client, make_user):
    h = await make_user()
    mid = (await client.post("/body-measurements", json=meas(), headers=h)).json()["id"]
    r = await client.delete(f"/body-measurements/{mid}", headers=h)
    assert r.status_code == 204 and r.content == b""
    assert (await client.get("/body-measurements", headers=h)).json() == []
    r = await client.delete(f"/body-measurements/{mid}", headers=h)
    assert (r.status_code, r.json()) == (404, {"error": "Medida não encontrada."})


async def test_measurement_isolation_between_users(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    mid = (await client.post("/body-measurements", json=meas(), headers=a)).json()["id"]
    assert (await client.get("/body-measurements", headers=b)).json() == []
    r = await client.delete(f"/body-measurements/{mid}", headers=b)
    assert (r.status_code, r.json()) == (404, {"error": "Medida não encontrada."})
    assert len((await client.get("/body-measurements", headers=a)).json()) == 1  # intacta


async def test_delete_with_huge_or_non_numeric_id_is_400(client, make_user):
    h = await make_user()
    assert (
        await client.delete("/body-measurements/99999999999999999999", headers=h)
    ).status_code == 400
    assert (await client.delete("/body-photos/abc", headers=h)).status_code == 400


# --- fotos ---


async def test_photo_create_list_order_and_trim(client, make_user):
    h = await make_user()
    r = await client.post("/body-photos", json=photo("  Peitoral  ", day(3)), headers=h)
    assert r.status_code == 201
    assert {k: v for k, v in r.json().items() if k != "id"} == {
        "muscleGroup": "Peitoral",
        "photoUrl": "https://img.test/a.jpg",
        "capturedAt": day(3),
    }
    await client.post("/body-photos", json=photo("Costas", day(0)), headers=h)
    await client.post("/body-photos", json=photo("Peitoral", day(9)), headers=h)
    r = await client.get("/body-photos", headers=h)
    assert [p["capturedAt"] for p in r.json()] == [day(0), day(3), day(9)]


async def test_photo_filter_is_case_insensitive_and_blank_means_all(client, make_user):
    h = await make_user()
    await client.post("/body-photos", json=photo("Peitoral", day(1)), headers=h)
    await client.post("/body-photos", json=photo("Costas", day(2)), headers=h)
    r = await client.get("/body-photos", params={"muscleGroup": "PEITORAL"}, headers=h)
    assert [p["muscleGroup"] for p in r.json()] == ["Peitoral"]
    r = await client.get("/body-photos", params={"muscleGroup": " peitoral "}, headers=h)
    assert len(r.json()) == 1
    for blank in ("", "   "):
        r = await client.get("/body-photos", params={"muscleGroup": blank}, headers=h)
        assert len(r.json()) == 2
    r = await client.get("/body-photos", params={"muscleGroup": "pernas"}, headers=h)
    assert r.json() == []


async def test_photo_rejects_http_url_and_future_date(client, make_user):
    h = await make_user()
    r = await client.post("/body-photos", json=photo(url="http://img.test/a.jpg"), headers=h)
    assert r.status_code == 400 and "photoUrl" in r.json()["fields"]
    r = await client.post("/body-photos", json=photo(at=FUTURE), headers=h)
    assert r.status_code == 400 and "capturedAt" in r.json()["fields"]
    r = await client.post("/body-photos", json=photo(group="  "), headers=h)
    assert r.status_code == 400 and "muscleGroup" in r.json()["fields"]


async def test_photo_delete_404_and_isolation(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    pid = (await client.post("/body-photos", json=photo(), headers=a)).json()["id"]
    assert (await client.get("/body-photos", headers=b)).json() == []
    r = await client.delete(f"/body-photos/{pid}", headers=b)
    assert (r.status_code, r.json()) == (404, {"error": "Foto não encontrada."})
    assert (await client.delete(f"/body-photos/{pid}", headers=a)).status_code == 204
    r = await client.delete(f"/body-photos/{pid}", headers=a)
    assert r.status_code == 404


# --- metas ---


async def test_goal_create_without_measurements_has_null_derived_fields(client, make_user):
    h = await make_user()
    r = await client.post("/body-weight-goals", json={"targetWeightKg": 75}, headers=h)
    assert r.status_code == 201
    body = r.json()
    assert body["createdAt"].endswith("Z")
    assert {k: v for k, v in body.items() if k not in ("id", "createdAt")} == {
        "targetWeightKg": 75,
        "targetDate": None,
        "startWeightKg": None,
        "currentWeightKg": None,
        "direction": None,
        "achieved": False,
        "achievedOn": None,
    }


async def test_goal_validation(client, make_user):
    h = await make_user()
    r = await client.post("/body-weight-goals", json={"targetWeightKg": 5}, headers=h)
    assert r.status_code == 400 and "targetWeightKg" in r.json()["fields"]
    r = await client.post(
        "/body-weight-goals", json={"targetWeightKg": 70, "targetDate": day(1)}, headers=h
    )
    assert r.status_code == 400 and "targetDate" in r.json()["fields"]
    r = await client.post(
        "/body-weight-goals", json={"targetWeightKg": 70, "targetDate": day(0)}, headers=h
    )
    assert r.status_code == 201 and r.json()["targetDate"] == day(0)


@pytest.fixture
def goal_created_10_days_ago():
    """Relógio fixo: a meta nasce há 10 dias (as medidas mais novas ficam depois da criação)."""
    from app.api.deps import get_clock
    from app.main import app

    created = datetime.combine(TODAY - timedelta(days=10), time(12, 0))
    app.dependency_overrides[get_clock] = lambda: lambda: created
    yield
    app.dependency_overrides.pop(get_clock, None)


async def test_goal_derived_fields_follow_measurements(client, make_user, goal_created_10_days_ago):
    h = await make_user()
    # medidas anteriores à criação da meta: baseline = a mais recente delas (80)
    await client.post("/body-measurements", json=meas(82, day(15)), headers=h)
    await client.post("/body-measurements", json=meas(80, day(12)), headers=h)
    await client.post("/body-weight-goals", json={"targetWeightKg": 75}, headers=h)
    g = (await client.get("/body-weight-goals", headers=h)).json()[0]
    assert (g["startWeightKg"], g["currentWeightKg"], g["direction"]) == (80, 80, "cut")
    assert g["achieved"] is False and g["achievedOn"] is None

    # medida posterior que cruza o alvo: a meta passa a atingida, sem nada gravado na meta
    hit = (await client.post("/body-measurements", json=meas(74.5, day(5)), headers=h)).json()
    g = (await client.get("/body-weight-goals", headers=h)).json()[0]
    assert g["startWeightKg"] == 80  # medidas depois da criação não mexem no baseline
    assert g["achieved"] is True and g["achievedOn"] == day(5) and g["currentWeightKg"] == 74.5

    # apagar a medida que atingiu a meta desfaz o `achieved` (prova que é derivado)
    assert (await client.delete(f"/body-measurements/{hit['id']}", headers=h)).status_code == 204
    g = (await client.get("/body-weight-goals", headers=h)).json()[0]
    assert g["achieved"] is False and g["achievedOn"] is None and g["currentWeightKg"] == 80


async def test_goal_bulk_and_list_order_newest_first(client, make_user):
    h = await make_user()
    await client.post("/body-measurements", json=meas(70, day(2)), headers=h)
    first = (await client.post("/body-weight-goals", json={"targetWeightKg": 75}, headers=h)).json()
    second = (
        await client.post("/body-weight-goals", json={"targetWeightKg": 65}, headers=h)
    ).json()
    goals = (await client.get("/body-weight-goals", headers=h)).json()
    assert [g["id"] for g in goals] == [second["id"], first["id"]]
    assert [g["direction"] for g in goals] == ["cut", "bulk"]


async def test_goal_delete_404_and_isolation(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    gid = (await client.post("/body-weight-goals", json={"targetWeightKg": 70}, headers=a)).json()[
        "id"
    ]
    assert (await client.get("/body-weight-goals", headers=b)).json() == []
    r = await client.delete(f"/body-weight-goals/{gid}", headers=b)
    assert (r.status_code, r.json()) == (404, {"error": "Meta não encontrada."})
    assert (await client.delete(f"/body-weight-goals/{gid}", headers=a)).status_code == 204
    assert (await client.delete(f"/body-weight-goals/{gid}", headers=a)).status_code == 404


async def test_goal_measurements_of_other_users_are_not_used(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    await client.post("/body-measurements", json=meas(60, day(1)), headers=b)
    await client.post("/body-weight-goals", json={"targetWeightKg": 70}, headers=a)
    g = (await client.get("/body-weight-goals", headers=a)).json()[0]
    assert g["startWeightKg"] is None and g["achieved"] is False
