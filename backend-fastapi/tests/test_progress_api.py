"""GET /workouts/progress (Postgres real, usuários via /auth/register, relógio injetado)."""

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import text

from app.api.deps import get_clock
from app.core.database import SessionLocal
from app.main import app
from app.models.workout import WorkoutSession

NOW = datetime(2026, 11, 25, 15, 0, 0)  # quarta-feira


@pytest.fixture
def fixed_clock():
    app.dependency_overrides[get_clock] = lambda: lambda: NOW
    yield NOW
    app.dependency_overrides.pop(get_clock, None)


def workout_body(name="Peito", schedule=None, weight=60, prev=50, extra_sets=()):
    return {
        "name": name,
        "code": "A",
        "schedule": schedule,
        "exercises": [
            {
                "name": "Supino",
                "muscle": "Peito",
                "sets": [{"reps": 10, "weight": weight, "done": False, "prev": prev}, *extra_sets],
            }
        ],
    }


async def create_workout(client, h, **kw):
    r = await client.post("/workouts", json=workout_body(**kw), headers=h)
    assert r.status_code == 200
    return r.json()


async def do_session(client, h, w, weight=60, reps=10):
    ex = w["exercises"][0]["id"]
    body = {
        "exercises": [
            {
                "exerciseId": ex,
                "sets": [{"setIndex": 0, "weight": weight, "reps": reps, "done": True}],
            }
        ]
    }
    r = await client.post(f"/workouts/{w['id']}/session", json=body, headers=h)
    assert r.status_code == 200


async def add_session_row(workout_id, user_id, executed_at):
    async with SessionLocal() as s:
        s.add(
            WorkoutSession(
                workout_id=workout_id,
                user_id=user_id,
                executed_at=executed_at,
                duration_minutes=30,
                sets_completed=1,
                total_volume=100.0,
            )
        )
        await s.commit()


async def user_id(email="ana@example.com"):
    async with SessionLocal() as s:
        result = await s.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email})
        return result.scalar_one()


async def test_progress_requires_auth(client):
    r = await client.get("/workouts/progress")
    assert r.status_code == 401 and "error" in r.json()


async def test_progress_route_is_not_swallowed_by_workout_id(client, make_user):
    h = await make_user()
    r = await client.get("/workouts/progress", headers=h)
    assert r.status_code == 200  # se /{id} viesse antes, seria 400 ("progress" não é int)


async def test_progress_empty_user_returns_zeros_and_empty_lists(client, make_user):
    h = await make_user()
    r = await client.get("/workouts/progress", headers=h)
    assert r.json() == {
        "totalVolume": 0.0,
        "totalSetsCompleted": 0,
        "totalWorkouts": 0,
        "volumePerWorkout": [],
        "workoutLabels": [],
        "exercises": [],
        "currentStreak": 0,
    }


async def test_progress_totals_sum_every_session_of_the_same_workout(client, make_user):
    """Regressão do ARCHITECTURE.md: o volume global soma WorkoutSession, não o SetData."""
    h = await make_user()
    w = await create_workout(client, h)
    for _ in range(3):
        await do_session(client, h, w, weight=60, reps=10)  # 600 por sessão
    body = (await client.get("/workouts/progress", headers=h)).json()
    assert body["totalVolume"] == 1800.0  # 3 x 600, não 600 (SetData guarda só a última)
    assert body["totalSetsCompleted"] == 3
    assert body["totalWorkouts"] == 1
    assert body["volumePerWorkout"] == [600.0]  # por treino: séries feitas atuais
    assert body["workoutLabels"] == ["Peito"]


async def test_progress_exercise_payload_is_camel_case_with_nulls_present(client, make_user):
    h = await make_user()
    w = await create_workout(client, h)
    await do_session(client, h, w, weight=60, reps=10)
    ex = (await client.get("/workouts/progress", headers=h)).json()["exercises"][0]
    # a sessão copia o peso anterior (60) para prev, então delta = 0
    assert ex == {
        "name": "Supino",
        "muscle": "Peito",
        "currentWeight": 60.0,
        "prevWeight": 60.0,
        "delta": 0.0,
        "totalSets": 1,
        "volume": 600.0,
        "suggestion": "subir_carga",  # série feita, peso igual ao anterior
    }


async def test_progress_suggestion_null_present_without_previous_weight(client, make_user):
    h = await make_user()
    await create_workout(client, h, prev=None)
    ex = (await client.get("/workouts/progress", headers=h)).json()["exercises"][0]
    assert "suggestion" in ex and ex["suggestion"] is None


async def test_progress_volume_per_workout_follows_id_order(client, make_user):
    h = await make_user()
    for name in ("Zeta", "Alfa", "Meio"):  # ordem de criação != ordem alfabética
        w = await create_workout(client, h, name=name)
        await do_session(client, h, w)
    body = (await client.get("/workouts/progress", headers=h)).json()
    assert body["workoutLabels"] == ["Zeta", "Alfa", "Meio"]
    assert body["volumePerWorkout"] == [600.0, 600.0, 600.0]


async def test_progress_isolated_between_users(client, make_user):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    w = await create_workout(client, a)
    await do_session(client, a, w)
    body = (await client.get("/workouts/progress", headers=b)).json()
    assert body["totalVolume"] == 0.0 and body["totalWorkouts"] == 0 and body["exercises"] == []
    assert body["currentStreak"] == 0


async def test_progress_streak_with_injected_clock(client, make_user, fixed_clock):
    h = await make_user()
    w = await create_workout(client, h, schedule="Seg · Qua")  # hoje (qua) e segunda
    uid = await user_id()
    # sessões na segunda 23 e na quarta anterior (18)
    await add_session_row(w["id"], uid, datetime.combine(NOW.date() - timedelta(days=2), time(9)))
    await add_session_row(w["id"], uid, datetime.combine(NOW.date() - timedelta(days=7), time(9)))
    # hoje (quarta) agendada e sem sessão: não quebra; seg 23 e qua 18 contam; seg 16 quebra
    assert (await client.get("/workouts/progress", headers=h)).json()["currentStreak"] == 2

    await add_session_row(w["id"], uid, datetime.combine(NOW.date(), time(8)))
    assert (await client.get("/workouts/progress", headers=h)).json()["currentStreak"] == 3


async def test_progress_streak_zero_without_schedule(client, make_user, fixed_clock):
    h = await make_user()
    w = await create_workout(client, h, schedule=None)
    uid = await user_id()
    await add_session_row(w["id"], uid, NOW)
    assert (await client.get("/workouts/progress", headers=h)).json()["currentStreak"] == 0


async def test_progress_streak_counts_sessions_older_than_90_days(client, make_user, fixed_clock):
    h = await make_user()
    w = await create_workout(client, h, schedule="Qua")
    uid = await user_id()
    for weeks_ago in range(0, 20):  # 140 dias de quartas consecutivas
        day = NOW.date() - timedelta(days=7 * weeks_ago)
        await add_session_row(w["id"], uid, datetime.combine(day, time(7)))
    assert (await client.get("/workouts/progress", headers=h)).json()["currentStreak"] == 20


async def test_progress_streak_of_other_users_does_not_leak(client, make_user, fixed_clock):
    a = await make_user("a@example.com")
    b = await make_user("b@example.com")
    w = await create_workout(client, a, schedule="Qua")
    await add_session_row(w["id"], await user_id("a@example.com"), NOW)
    await create_workout(client, b, schedule="Qua")
    assert (await client.get("/workouts/progress", headers=b)).json()["currentStreak"] == 0
    assert (await client.get("/workouts/progress", headers=a)).json()["currentStreak"] == 1
