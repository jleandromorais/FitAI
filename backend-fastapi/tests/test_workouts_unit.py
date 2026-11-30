from app.models.workout import Exercise, SetData, Workout, WorkoutTag
from app.schemas.workout import SessionRequest, WorkoutRequest
from app.services.workout import to_dto


def make_workout() -> Workout:
    w = Workout(id=1, user_id=1, name="A", code="A", schedule=None)
    w.tags = [WorkoutTag(tag="x")]
    e1 = Exercise(id=10, name="Supino", muscle=None, rest_seconds=None, position=0)
    e1.sets = [
        SetData(id=100, reps=10, weight=60.0, done=False, prev=None, position=0),
        SetData(id=101, reps=8, weight=62.5, done=True, prev=60.0, position=1),
    ]
    e2 = Exercise(id=11, name="Remada", muscle="Costas", rest_seconds=60, position=1)
    e2.sets = [SetData(id=102, reps=None, weight=None, done=None, prev=None, position=0)]
    w.exercises = [e1, e2]
    return w


def test_to_dto_computed_fields():
    dto = to_dto(make_workout())
    assert dto.total_sets == 3
    assert dto.duration == 9
    assert dto.volume == 1100.0  # 60*10 + 62.5*8 + 0
    assert dto.last_done is None
    assert dto.tags == ["x"]


def test_to_dto_json_is_camel_case_with_nulls():
    body = to_dto(make_workout()).model_dump(mode="json", by_alias=True)
    assert set(body) == {
        "id", "name", "code", "schedule", "tags", "exercises",
        "duration", "totalSets", "volume", "lastDone",
    }  # fmt: skip
    assert body["schedule"] is None and body["lastDone"] is None
    ex = body["exercises"][0]
    assert ex["muscle"] is None and ex["restSeconds"] is None
    assert body["exercises"][1]["sets"][0] == {
        "id": 102, "reps": None, "weight": None, "done": None, "prev": None,
    }  # fmt: skip


def test_empty_workout():
    w = Workout(id=2, user_id=1, name="B", code="B", schedule=None)
    w.tags, w.exercises = [], []
    dto = to_dto(w)
    assert (dto.total_sets, dto.duration, dto.volume) == (0, 0, 0.0)


def test_request_accepts_camel_and_snake():
    r = WorkoutRequest.model_validate(
        {"name": "A", "code": "A", "exercises": [{"name": "x", "restSeconds": 30}]}
    )
    assert r.exercises[0].rest_seconds == 30
    s = SessionRequest.model_validate(
        {"durationMinutes": 5, "exercises": [{"exerciseId": 1, "sets": [{"setIndex": 0}]}]}
    )
    assert s.duration_minutes == 5 and s.exercises[0].sets[0].set_index == 0
