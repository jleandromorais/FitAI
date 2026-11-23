import logging
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.core.database import SessionLocal
from app.core.security import utcnow
from app.main import app
from app.messaging.audit import get_audit_publisher
from app.models.workout import SetData, WorkoutSession

WORKOUT = {
    "name": "Peito",
    "code": "A",
    "exercises": [
        {
            "name": "Supino",
            "sets": [
                {"reps": 10, "weight": 60},
                {"reps": 8, "weight": 62.5},
                {"reps": 6, "weight": 65},
            ],
        },
        {"name": "Crucifixo", "sets": [{"reps": 12, "weight": 20}]},
    ],
}


async def setup_workout(client, make_user, email="ana@example.com"):
    h = await make_user(email)
    r = await client.post("/workouts", json=WORKOUT, headers=h)
    assert r.status_code == 200
    return h, r.json()


def session_body(ex_id, sets, **extra):
    return {"exercises": [{"exerciseId": ex_id, "sets": sets}], **extra}


async def all_sessions():
    async with SessionLocal() as s:
        return (await s.execute(select(WorkoutSession).order_by(WorkoutSession.id))).scalars().all()


# --- POST /workouts/{id}/session ---


async def test_session_sums_volume_and_updates_sets(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    body = session_body(
        ex,
        [
            {"setIndex": 0, "weight": 62.5, "reps": 10, "done": True},  # 625
            {"setIndex": 1, "weight": 65, "reps": 7, "done": True},  # 455
            {"setIndex": 2, "weight": 70, "reps": 5, "done": False},  # não conta
        ],
        durationMinutes=45,
        notes="ignorado",
    )
    r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    assert r.status_code == 200
    assert r.json() == {"setsCompleted": 2, "totalVolume": 1080.0, "durationMinutes": 45}

    after = (await client.get(f"/workouts/{w['id']}", headers=h)).json()
    sets = after["exercises"][0]["sets"]
    assert [(s["weight"], s["reps"], s["done"], s["prev"]) for s in sets] == [
        (62.5, 10, True, 60.0),
        (65.0, 7, True, 62.5),
        (70.0, 5, False, 65.0),
    ]
    # Exercício não enviado fica intacto.
    assert after["exercises"][1]["sets"][0]["weight"] == 20

    rows = await all_sessions()
    assert len(rows) == 1
    s = rows[0]
    assert (s.workout_id, s.duration_minutes, s.sets_completed, s.total_volume) == (
        w["id"],
        45,
        2,
        1080.0,
    )
    assert abs((utcnow() - s.executed_at).total_seconds()) < 60  # UTC sem fuso


async def test_session_volume_rounds_to_one_decimal(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    body = session_body(ex, [{"setIndex": 0, "weight": 12.25, "reps": 3, "done": True}])
    r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    assert r.json()["totalVolume"] == 36.8  # 36.75 -> half up, como o Math.round do Java


async def test_session_prev_gets_old_weight_even_without_weight(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    body = session_body(ex, [{"setIndex": 1, "done": True}])  # sem peso nem reps
    r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    # Mantém weight 62.5 e reps 8 -> volume 500; prev = 62.5
    assert r.json() == {"setsCompleted": 1, "totalVolume": 500.0, "durationMinutes": 0}
    s = (await client.get(f"/workouts/{w['id']}", headers=h)).json()["exercises"][0]["sets"][1]
    assert (s["weight"], s["reps"], s["prev"], s["done"]) == (62.5, 8, 62.5, True)


async def test_session_not_done_has_no_volume_and_resets_done(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    url = f"/workouts/{w['id']}/session"
    await client.post(url, json=session_body(ex, [{"setIndex": 0, "done": True}]), headers=h)
    # done ausente/false: a série vira não feita e não soma volume.
    r = await client.post(url, json=session_body(ex, [{"setIndex": 0, "weight": 100}]), headers=h)
    assert r.json() == {"setsCompleted": 0, "totalVolume": 0.0, "durationMinutes": 0}
    s = (await client.get(f"/workouts/{w['id']}", headers=h)).json()["exercises"][0]["sets"][0]
    assert s["done"] is False and s["weight"] == 100


async def test_session_ignores_invalid_ids_and_indexes_with_warning(client, make_user, caplog):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    body = {
        "exercises": [
            {"exerciseId": 999999, "sets": [{"setIndex": 0, "done": True}]},
            {
                "exerciseId": ex,
                "sets": [
                    {"setIndex": None, "done": True},
                    {"setIndex": -1, "done": True},
                    {"setIndex": 3, "done": True},
                    {"done": True},
                    {"setIndex": 0, "weight": 10, "reps": 10, "done": True},
                ],
            },
        ]
    }
    with caplog.at_level(logging.WARNING, logger="app.services.workout"):
        r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    assert r.status_code == 200
    assert r.json() == {"setsCompleted": 1, "totalVolume": 100.0, "durationMinutes": 0}
    warnings = [m for m in caplog.messages if "ignorado" in m]
    assert len(warnings) == 5  # 1 exerciseId + 4 setIndex


async def test_session_exercise_of_another_workout_is_ignored(client, make_user):
    h, w = await setup_workout(client, make_user)
    other = (await client.post("/workouts", json=WORKOUT, headers=h)).json()
    foreign = other["exercises"][0]["id"]
    body = session_body(foreign, [{"setIndex": 0, "done": True}])
    r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    assert r.json()["setsCompleted"] == 0
    after = (await client.get(f"/workouts/{other['id']}", headers=h)).json()
    assert after["exercises"][0]["sets"][0]["done"] is False
    assert len(await all_sessions()) == 1  # a sessão é registrada mesmo sem séries válidas


async def test_session_validation(client, make_user):
    h, w = await setup_workout(client, make_user)
    url = f"/workouts/{w['id']}/session"
    ex = w["exercises"][0]["id"]

    r = await client.post(url, json={}, headers=h)
    assert r.status_code == 400 and "exercises" in r.json()["fields"]
    r = await client.post(url, json={"exercises": [{"sets": []}]}, headers=h)
    assert r.status_code == 400 and "exercises.0.exerciseId" in r.json()["fields"]
    r = await client.post(url, json={"exercises": [{"exerciseId": ex}]}, headers=h)
    assert r.status_code == 400 and "exercises.0.sets" in r.json()["fields"]
    r = await client.post(url, json=session_body(ex, [{"setIndex": 0, "reps": -1}]), headers=h)
    assert r.status_code == 400 and "exercises.0.sets.0.reps" in r.json()["fields"]
    r = await client.post(url, json=session_body(ex, [{"setIndex": 0, "weight": -1}]), headers=h)
    assert r.status_code == 400
    assert await all_sessions() == []


async def test_session_not_found(client, make_user):
    h = await make_user()
    r = await client.post("/workouts/777/session", json={"exercises": []}, headers=h)
    assert r.status_code == 404 and r.json() == {"error": "Treino não encontrado."}


# --- GET /workouts/sessions/recent ---


async def test_recent_sessions_order_filter_and_shape(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    url = f"/workouts/{w['id']}/session"
    for minutes in (10, 20, 30):
        body = session_body(ex, [{"setIndex": 0, "weight": 10, "reps": 10, "done": True}])
        r = await client.post(url, json={**body, "durationMinutes": minutes}, headers=h)
        assert r.status_code == 200
    # Envelhece: a 1ª (10 min) em 40 dias, a 2ª (20 min) em 5 dias.
    rows = await all_sessions()
    async with SessionLocal() as s:
        for row, delta in ((rows[0], 40), (rows[1], 5)):
            await s.execute(
                update(WorkoutSession)
                .where(WorkoutSession.id == row.id)
                .values(executed_at=utcnow() - timedelta(days=delta))
            )
        await s.commit()

    r = await client.get("/workouts/sessions/recent", headers=h)  # padrão: 30 dias
    assert r.status_code == 200
    got = r.json()
    assert [g["durationMinutes"] for g in got] == [30, 20]  # mais recente primeiro; sem a de 40d
    assert set(got[0]) == {
        "workoutId", "workoutName", "workoutCode", "executedAt",
        "durationMinutes", "setsCompleted", "totalVolume",
    }  # fmt: skip
    assert got[0]["workoutId"] == w["id"]
    assert (got[0]["workoutName"], got[0]["workoutCode"]) == ("Peito", "A")
    assert (got[0]["setsCompleted"], got[0]["totalVolume"]) == (1, 100.0)
    assert "T" in got[0]["executedAt"]

    r = await client.get("/workouts/sessions/recent?days=3", headers=h)
    assert [g["durationMinutes"] for g in r.json()] == [30]
    r = await client.get("/workouts/sessions/recent?days=3650", headers=h)
    assert [g["durationMinutes"] for g in r.json()] == [30, 20, 10]


async def test_recent_sessions_only_own_and_empty(client, make_user):
    ha, w = await setup_workout(client, make_user, "a@example.com")
    hb = await make_user("b@example.com", "Bia")
    ex = w["exercises"][0]["id"]
    await client.post(
        f"/workouts/{w['id']}/session", json=session_body(ex, [{"setIndex": 0}]), headers=ha
    )
    assert len((await client.get("/workouts/sessions/recent", headers=ha)).json()) == 1
    r = await client.get("/workouts/sessions/recent", headers=hb)
    assert r.status_code == 200 and r.json() == []


@pytest.mark.parametrize("days", ["0", "3651", "-1", "abc"])
async def test_recent_sessions_days_out_of_range(client, make_user, days):
    h = await make_user()
    r = await client.get(f"/workouts/sessions/recent?days={days}", headers=h)
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "Dados inválidos."  # com "fields": diferença aceita (D10)
    assert "days" in body["fields"]


async def test_recent_route_is_not_shadowed_by_id_route(client, make_user):
    h = await make_user()
    r = await client.get("/workouts/sessions/recent", headers=h)
    assert r.status_code == 200 and r.json() == []


# --- auditoria ---


class RecordingAudit:
    def __init__(self):
        self.events = []

    async def publish(self, event_type, user_email, details=None):
        self.events.append((event_type, user_email, details))


@pytest.fixture
def audit():
    rec = RecordingAudit()
    app.dependency_overrides[get_audit_publisher] = lambda: rec
    yield rec
    app.dependency_overrides.pop(get_audit_publisher, None)


async def test_audit_events(client, make_user, audit):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    body = session_body(ex, [{"setIndex": 0, "weight": 10, "reps": 10, "done": True}])
    await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    await client.delete(f"/workouts/{w['id']}", headers=h)
    await client.delete(f"/workouts/{w['id']}", headers=h)  # 404: não publica

    workout_events = [e for e in audit.events if e[0].startswith("workout.")]
    assert workout_events == [
        ("workout.created", "ana@example.com", {"workoutId": w["id"]}),
        (
            "workout.session_completed",
            "ana@example.com",
            {"workoutId": w["id"], "setsCompleted": 1, "totalVolume": 100.0},
        ),
        ("workout.deleted", "ana@example.com", {"workoutId": w["id"]}),
    ]


async def test_set_rows_untouched_for_other_sets(client, make_user):
    h, w = await setup_workout(client, make_user)
    ex = w["exercises"][0]["id"]
    await client.post(
        f"/workouts/{w['id']}/session",
        json=session_body(ex, [{"setIndex": 0, "weight": 99, "done": True}]),
        headers=h,
    )
    async with SessionLocal() as s:
        sets = (await s.execute(select(SetData).order_by(SetData.id))).scalars().all()
    assert [x.weight for x in sets] == [99.0, 62.5, 65.0, 20.0]
    assert [x.prev for x in sets] == [60.0, None, None, None]
