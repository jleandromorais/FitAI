import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models.workout import Exercise, SetData, Workout, WorkoutSession, WorkoutTag

PAYLOAD = {
    "name": "Peito",
    "code": "A",
    "schedule": "seg, qui",
    "tags": ["força", "peito"],
    "exercises": [
        {
            "name": "Supino",
            "muscle": "Peito",
            "restSeconds": 90,
            "sets": [
                {"reps": 10, "weight": 60, "done": None, "prev": 55},
                {"reps": 8, "weight": 62.5, "done": True},
                {"reps": 6, "weight": 65},
            ],
        },
        {"name": "Crucifixo", "sets": []},
        {"name": "Tríceps", "muscle": "Braço", "sets": [{"reps": 12, "weight": 20}]},
    ],
}
NOT_FOUND = {"error": "Treino não encontrado."}


async def count(model) -> int:
    async with SessionLocal() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


async def create(client, headers, payload=None):
    r = await client.post("/workouts", json=payload or PAYLOAD, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


# --- autenticação ---


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/workouts"),
        ("GET", "/workouts/1"),
        ("POST", "/workouts"),
        ("PUT", "/workouts/1"),
        ("DELETE", "/workouts/1"),
        ("POST", "/workouts/1/session"),
        ("GET", "/workouts/sessions/recent"),
    ],
)
async def test_routes_require_token(client, method, path):
    r = await client.request(method, path, json={} if method in ("POST", "PUT") else None)
    assert r.status_code == 401
    assert "error" in r.json()


# --- create / get / list ---


async def test_create_returns_dto_in_order(client, make_user):
    h = await make_user()
    dto = await create(client, h)
    assert dto["name"] == "Peito" and dto["code"] == "A" and dto["schedule"] == "seg, qui"
    assert dto["tags"] == ["força", "peito"]
    assert [e["name"] for e in dto["exercises"]] == ["Supino", "Crucifixo", "Tríceps"]
    sets = dto["exercises"][0]["sets"]
    assert [s["reps"] for s in sets] == [10, 8, 6]
    assert [s["done"] for s in sets] == [False, True, False]  # null vira false
    assert sets[0]["prev"] == 55
    assert dto["totalSets"] == 4
    assert dto["duration"] == 12
    assert dto["volume"] == 600 + 500 + 390 + 240
    assert dto["lastDone"] is None
    assert all(isinstance(e["id"], int) for e in dto["exercises"])
    assert dto["exercises"][1]["sets"] == []


async def test_create_persists_positions(client, make_user):
    h = await make_user()
    await create(client, h)
    async with SessionLocal() as s:
        ex = (await s.execute(select(Exercise).order_by(Exercise.id))).scalars().all()
        assert [e.position for e in ex] == [0, 1, 2]
        sets = (await s.execute(select(SetData).order_by(SetData.id))).scalars().all()
        assert [x.position for x in sets] == [0, 1, 2, 0]


async def test_create_minimal_and_nulls_present(client, make_user):
    h = await make_user()
    dto = await create(client, h, {"name": "X", "code": "B"})
    assert dto["schedule"] is None and dto["lastDone"] is None
    assert dto["tags"] == [] and dto["exercises"] == []
    assert (dto["totalSets"], dto["duration"], dto["volume"]) == (0, 0, 0.0)
    assert "schedule" in dto and "lastDone" in dto


async def test_create_duplicate_tags_are_deduplicated(client, make_user):
    h = await make_user()
    dto = await create(client, h, {"name": "X", "code": "B", "tags": ["a", "a", "b"]})
    assert dto["tags"] == ["a", "b"]


async def test_get_and_list(client, make_user):
    h = await make_user()
    a = await create(client, h)
    b = await create(client, h, {"name": "Costas", "code": "B"})
    r = await client.get(f"/workouts/{a['id']}", headers=h)
    assert r.status_code == 200 and r.json() == a
    r = await client.get("/workouts", headers=h)
    assert r.status_code == 200
    assert [w["id"] for w in r.json()] == [a["id"], b["id"]]
    assert r.json()[0] == a  # selectinload: sem MissingGreenlet e com tudo carregado


async def test_list_empty(client, make_user):
    h = await make_user()
    r = await client.get("/workouts", headers=h)
    assert r.status_code == 200 and r.json() == []


async def test_get_not_found(client, make_user):
    h = await make_user()
    r = await client.get("/workouts/9999", headers=h)
    assert r.status_code == 404
    assert r.json() == NOT_FOUND


# --- isolamento entre usuários ---


async def test_isolation_between_users(client, make_user):
    ha = await make_user("a@example.com")
    hb = await make_user("b@example.com", "Bia")
    w = await create(client, ha)
    wid = w["id"]
    ex_id = w["exercises"][0]["id"]

    assert (await client.get(f"/workouts/{wid}", headers=hb)).json() == NOT_FOUND
    r = await client.put(f"/workouts/{wid}", json=PAYLOAD, headers=hb)
    assert (r.status_code, r.json()) == (404, NOT_FOUND)
    r = await client.delete(f"/workouts/{wid}", headers=hb)
    assert (r.status_code, r.json()) == (404, NOT_FOUND)
    r = await client.post(
        f"/workouts/{wid}/session",
        json={"exercises": [{"exerciseId": ex_id, "sets": [{"setIndex": 0, "done": True}]}]},
        headers=hb,
    )
    assert (r.status_code, r.json()) == (404, NOT_FOUND)
    assert (await client.get("/workouts", headers=hb)).json() == []
    assert len((await client.get("/workouts", headers=ha)).json()) == 1
    assert await count(WorkoutSession) == 0
    # O treino do A continua intacto depois das tentativas do B.
    assert (await client.get(f"/workouts/{wid}", headers=ha)).json() == w


# --- validação ---


def with_exercise(**kw):
    return {"name": "X", "code": "A", "exercises": [{"name": "e", **kw}]}


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"name": "", "code": "A"}, "name"),
        ({"name": "   ", "code": "A"}, "name"),
        ({"code": "A"}, "name"),
        ({"name": "X", "code": "ABC"}, "code"),
        ({"name": "X", "code": ""}, "code"),
        ({"name": "X"}, "code"),
        ({"name": "X", "code": "A", "exercises": [{"name": ""}]}, "exercises.0.name"),
        (with_exercise(sets=[{"reps": -1}]), "exercises.0.sets.0.reps"),
        (with_exercise(sets=[{"weight": -0.5}]), "exercises.0.sets.0.weight"),
    ],
)
async def test_validation_400_with_fields(client, make_user, payload, field):
    h = await make_user()
    r = await client.post("/workouts", json=payload, headers=h)
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "Dados inválidos."
    assert field in body["fields"]
    assert await count(Workout) == 0


async def test_malformed_json(client, make_user):
    h = await make_user()
    r = await client.post(
        "/workouts", content="{nope", headers={**h, "Content-Type": "application/json"}
    )
    assert r.status_code == 400
    assert r.json() == {"error": "Corpo da requisição inválido."}


async def test_non_numeric_and_huge_id(client, make_user):
    h = await make_user()
    assert (await client.get("/workouts/abc", headers=h)).status_code == 400
    assert (await client.get(f"/workouts/{2**70}", headers=h)).status_code == 400


# --- update ---


async def test_put_replaces_everything_and_recreates_ids(client, make_user):
    h = await make_user()
    old = await create(client, h)
    new_payload = {
        "name": "Costas",
        "code": "B",
        "schedule": None,
        "tags": ["peito", "novo"],
        "exercises": [
            {"name": "Remada", "sets": [{"reps": 12, "weight": 40}, {"reps": 10, "weight": 45}]},
            {"name": "Puxada", "sets": [{"reps": 10, "weight": 30, "done": True}]},
        ],
    }
    r = await client.put(f"/workouts/{old['id']}", json=new_payload, headers=h)
    assert r.status_code == 200
    dto = r.json()
    assert dto["id"] == old["id"]
    assert (dto["name"], dto["code"], dto["schedule"]) == ("Costas", "B", None)
    assert dto["tags"] == ["peito", "novo"]
    assert [e["name"] for e in dto["exercises"]] == ["Remada", "Puxada"]
    old_ex_ids = {e["id"] for e in old["exercises"]}
    assert old_ex_ids.isdisjoint({e["id"] for e in dto["exercises"]})
    assert dto["totalSets"] == 3 and dto["volume"] == 480 + 450 + 300

    again = (await client.get(f"/workouts/{old['id']}", headers=h)).json()
    assert again == dto
    # Sem lixo: só os exercícios, séries e tags novos.
    assert await count(Exercise) == 2
    assert await count(SetData) == 3
    assert await count(WorkoutTag) == 2
    async with SessionLocal() as s:
        ex = (await s.execute(select(Exercise).order_by(Exercise.id))).scalars().all()
        assert [e.position for e in ex] == [0, 1]
        sets = (await s.execute(select(SetData).order_by(SetData.id))).scalars().all()
        assert [x.position for x in sets] == [0, 1, 0]


async def test_put_clearing_exercises_and_tags(client, make_user):
    h = await make_user()
    old = await create(client, h)
    r = await client.put(f"/workouts/{old['id']}", json={"name": "V", "code": "V"}, headers=h)
    assert r.status_code == 200
    assert r.json()["exercises"] == [] and r.json()["tags"] == []
    assert await count(Exercise) == 0 and await count(SetData) == 0
    assert await count(WorkoutTag) == 0


async def test_put_not_found_and_validation(client, make_user):
    h = await make_user()
    r = await client.put("/workouts/12345", json=PAYLOAD, headers=h)
    assert r.status_code == 404
    w = await create(client, h)
    r = await client.put(f"/workouts/{w['id']}", json={"name": "", "code": "A"}, headers=h)
    assert r.status_code == 400 and "name" in r.json()["fields"]
    assert (await client.get(f"/workouts/{w['id']}", headers=h)).json() == w


# --- delete ---


async def test_delete_cascades(client, make_user):
    h = await make_user()
    w = await create(client, h)
    keep = await create(client, h, {"name": "Fica", "code": "C", "exercises": [{"name": "e"}]})
    ex = w["exercises"][0]["id"]
    r = await client.post(
        f"/workouts/{w['id']}/session",
        json={"exercises": [{"exerciseId": ex, "sets": [{"setIndex": 0, "done": True}]}]},
        headers=h,
    )
    assert r.status_code == 200
    assert await count(WorkoutSession) == 1

    r = await client.delete(f"/workouts/{w['id']}", headers=h)
    assert r.status_code == 204 and r.content == b""
    assert (await client.get(f"/workouts/{w['id']}", headers=h)).status_code == 404
    assert await count(Workout) == 1
    assert await count(Exercise) == 1  # só o de "Fica"
    assert await count(SetData) == 0
    assert await count(WorkoutTag) == 0
    assert await count(WorkoutSession) == 0
    assert (await client.get(f"/workouts/{keep['id']}", headers=h)).status_code == 200
    assert (await client.delete(f"/workouts/{w['id']}", headers=h)).status_code == 404
