"""M9: tetos de tamanho em WorkoutRequest e SessionRequest (desvio: o Spring não limita)."""

import pytest

from app.schemas.workout import (
    MAX_EXERCISES,
    MAX_NOTES_CHARS,
    MAX_SETS_PER_EXERCISE,
    MAX_TAGS,
)


def test_limits_are_the_approved_values():
    assert (MAX_EXERCISES, MAX_SETS_PER_EXERCISE, MAX_TAGS, MAX_NOTES_CHARS) == (50, 20, 20, 2000)


def workout(exercises: int = 1, sets: int = 1, tags: int = 0) -> dict:
    return {
        "name": "Treino grande",
        "code": "A",
        "tags": [f"tag{i}" for i in range(tags)],
        "exercises": [
            {"name": f"Ex {e}", "sets": [{"reps": 10, "weight": 20} for _ in range(sets)]}
            for e in range(exercises)
        ],
    }


def assert_invalid(r, field: str) -> None:
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["error"] == "Dados inválidos."
    assert field in body["fields"], body["fields"]


# --- WorkoutRequest (POST e PUT) ---


async def test_workout_at_every_limit_is_accepted(client, make_user):
    h = await make_user()
    r = await client.post(
        "/workouts",
        json=workout(exercises=MAX_EXERCISES, sets=MAX_SETS_PER_EXERCISE, tags=MAX_TAGS),
        headers=h,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["exercises"]) == MAX_EXERCISES
    assert body["totalSets"] == MAX_EXERCISES * MAX_SETS_PER_EXERCISE
    assert len(body["tags"]) == MAX_TAGS


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        (workout(exercises=MAX_EXERCISES + 1), "exercises"),
        (workout(sets=MAX_SETS_PER_EXERCISE + 1), "exercises.0.sets"),
        (workout(tags=MAX_TAGS + 1), "tags"),
    ],
    ids=["exercises", "sets", "tags"],
)
async def test_workout_over_limit_is_400(client, make_user, payload, field):
    h = await make_user()
    assert_invalid(await client.post("/workouts", json=payload, headers=h), field)


async def test_put_also_enforces_limits(client, make_user):
    h = await make_user()
    created = (await client.post("/workouts", json=workout(), headers=h)).json()
    r = await client.put(
        f"/workouts/{created['id']}", json=workout(exercises=MAX_EXERCISES + 1), headers=h
    )
    assert_invalid(r, "exercises")


# --- SessionRequest ---


async def _workout_id(client, h) -> tuple[int, int]:
    w = (await client.post("/workouts", json=workout(), headers=h)).json()
    return w["id"], w["exercises"][0]["id"]


def session(exercise_id: int, *, exercises: int = 1, sets: int = 1, notes: str | None = None):
    body: dict = {
        "durationMinutes": 30,
        "exercises": [
            {
                "exerciseId": exercise_id,
                "sets": [{"setIndex": i, "done": True} for i in range(sets)],
            }
            for _ in range(exercises)
        ],
    }
    if notes is not None:
        body["notes"] = notes
    return body


async def test_session_at_limits_is_accepted(client, make_user):
    h = await make_user()
    wid, eid = await _workout_id(client, h)
    body = session(
        eid, exercises=MAX_EXERCISES, sets=MAX_SETS_PER_EXERCISE, notes="n" * MAX_NOTES_CHARS
    )
    r = await client.post(f"/workouts/{wid}/session", json=body, headers=h)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"notes": "n" * (MAX_NOTES_CHARS + 1)}, "notes"),
        ({"exercises": MAX_EXERCISES + 1}, "exercises"),
        ({"sets": MAX_SETS_PER_EXERCISE + 1}, "exercises.0.sets"),
    ],
    ids=["notes", "exercises", "sets"],
)
async def test_session_over_limit_is_400(client, make_user, kwargs, field):
    h = await make_user()
    wid, eid = await _workout_id(client, h)
    r = await client.post(f"/workouts/{wid}/session", json=session(eid, **kwargs), headers=h)
    assert_invalid(r, field)
