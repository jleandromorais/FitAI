"""Testes unitários (sem banco): validação dos schemas de corpo e `evaluate()` da meta."""

from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core.clock import today_utc
from app.schemas.body import BodyMeasurementRequest, BodyPhotoRequest, BodyWeightGoalRequest
from app.services.body import evaluate

TODAY = today_utc()


def measurement(**over):
    return {"weightKg": 80, "measuredAt": TODAY.isoformat(), **over}


def fails(model, data, field):
    with pytest.raises(ValidationError) as exc:
        model.model_validate(data)
    assert any(e["loc"][0] == field for e in exc.value.errors())


# --- BodyMeasurementRequest ---


@pytest.mark.parametrize("weight", [20, 20.0, 500, 78.4])
def test_measurement_weight_inside_range(weight):
    assert BodyMeasurementRequest.model_validate(measurement(weightKg=weight)).weight_kg == weight


@pytest.mark.parametrize("weight", [19.99, 500.01, 0, -1])
def test_measurement_weight_outside_range(weight):
    fails(BodyMeasurementRequest, measurement(weightKg=weight), "weightKg")


def test_measurement_weight_required():
    fails(BodyMeasurementRequest, {"measuredAt": TODAY.isoformat()}, "weightKg")


@pytest.mark.parametrize(("field", "ok", "bad"), [
    ("heightCm", (50, 260), (49.9, 260.1)),
    ("bodyFatPct", (1, 70), (0.9, 70.1)),
])  # fmt: skip
def test_measurement_optional_ranges(field, ok, bad):
    for v in ok:
        BodyMeasurementRequest.model_validate(measurement(**{field: v}))
    for v in bad:
        fails(BodyMeasurementRequest, measurement(**{field: v}), field)
    assert BodyMeasurementRequest.model_validate(measurement()).height_cm is None


def test_measurement_date_cannot_be_future():
    BodyMeasurementRequest.model_validate(measurement(measuredAt=TODAY.isoformat()))
    BodyMeasurementRequest.model_validate(measurement(measuredAt="2020-01-01"))
    fails(
        BodyMeasurementRequest,
        measurement(measuredAt=(TODAY + timedelta(days=1)).isoformat()),
        "measuredAt",
    )
    fails(BodyMeasurementRequest, {"weightKg": 80}, "measuredAt")


def test_measurement_note_is_trimmed_and_blank_becomes_null():
    assert BodyMeasurementRequest.model_validate(measurement(note="  oi  ")).note == "oi"
    assert BodyMeasurementRequest.model_validate(measurement(note="   ")).note is None
    assert BodyMeasurementRequest.model_validate(measurement(note="")).note is None
    assert BodyMeasurementRequest.model_validate(measurement(note="a" * 280)).note == "a" * 280
    fails(BodyMeasurementRequest, measurement(note="a" * 281), "note")


# --- BodyPhotoRequest ---


def photo(**over):
    return {
        "muscleGroup": "Peitoral",
        "photoUrl": "https://x.test/a.jpg",
        "capturedAt": TODAY.isoformat(),
        **over,
    }


def test_photo_valid():
    p = BodyPhotoRequest.model_validate(photo())
    assert (p.muscle_group, p.photo_url) == ("Peitoral", "https://x.test/a.jpg")


@pytest.mark.parametrize(
    "url",
    ["http://x.test/a.jpg", "javascript:alert(1)", "https://", "", "ftp://x/a", "https://a\nb"],
)
def test_photo_url_must_be_https(url):
    fails(BodyPhotoRequest, photo(photoUrl=url), "photoUrl")


def test_photo_url_max_length():
    BodyPhotoRequest.model_validate(photo(photoUrl="https://" + "a" * 2040))
    fails(BodyPhotoRequest, photo(photoUrl="https://" + "a" * 2041), "photoUrl")


def test_photo_muscle_group_rules():
    BodyPhotoRequest.model_validate(photo(muscleGroup="a" * 50))
    fails(BodyPhotoRequest, photo(muscleGroup="a" * 51), "muscleGroup")
    fails(BodyPhotoRequest, photo(muscleGroup="   "), "muscleGroup")
    fails(
        BodyPhotoRequest,
        {"photoUrl": "https://x.test/a", "capturedAt": TODAY.isoformat()},
        "muscleGroup",
    )


def test_photo_captured_at_cannot_be_future():
    fails(BodyPhotoRequest, photo(capturedAt=(TODAY + timedelta(days=1)).isoformat()), "capturedAt")


# --- BodyWeightGoalRequest ---


@pytest.mark.parametrize("w", [20, 500, 75.5])
def test_goal_target_inside_range(w):
    BodyWeightGoalRequest.model_validate({"targetWeightKg": w})


@pytest.mark.parametrize("w", [19.9, 500.1])
def test_goal_target_outside_range(w):
    fails(BodyWeightGoalRequest, {"targetWeightKg": w}, "targetWeightKg")


def test_goal_target_date_optional_but_not_past():
    assert BodyWeightGoalRequest.model_validate({"targetWeightKg": 70}).target_date is None
    BodyWeightGoalRequest.model_validate({"targetWeightKg": 70, "targetDate": TODAY.isoformat()})
    fails(
        BodyWeightGoalRequest,
        {"targetWeightKg": 70, "targetDate": (TODAY - timedelta(days=1)).isoformat()},
        "targetDate",
    )


# --- evaluate() ---

CREATED = datetime(2026, 6, 15, 12, 0, 0)


def goal(target, created=CREATED):
    return SimpleNamespace(id=1, target_weight_kg=target, target_date=None, created_at=created)


def meas(day, weight):
    return SimpleNamespace(measured_at=date(2026, 6, day), weight_kg=weight)


def test_evaluate_without_measurements_returns_raw_fields_only():
    dto = evaluate(goal(70), [])
    assert (dto.start_weight_kg, dto.current_weight_kg, dto.direction) == (None, None, None)
    assert dto.achieved is False and dto.achieved_on is None
    assert dto.target_weight_kg == 70


def test_evaluate_cut_not_yet_achieved():
    dto = evaluate(goal(75), [meas(10, 80), meas(14, 78)])
    assert (dto.start_weight_kg, dto.current_weight_kg) == (78, 78)  # baseline = mais recente <= 15
    assert dto.direction == "cut" and dto.achieved is False and dto.achieved_on is None


def test_evaluate_cut_achieved_on_first_crossing_day():
    dto = evaluate(goal(75), [meas(10, 80), meas(20, 76), meas(22, 75), meas(25, 74)])
    # baseline 80 (dia 10); o 1º peso <= 75 é o do dia 22, não o mais recente
    assert dto.direction == "cut" and dto.achieved is True
    assert dto.achieved_on == date(2026, 6, 22)
    assert dto.start_weight_kg == 80 and dto.current_weight_kg == 74


def test_evaluate_bulk_achieved_and_not():
    dto = evaluate(goal(85), [meas(10, 80), meas(20, 84), meas(24, 86)])
    assert dto.direction == "bulk" and dto.achieved is True
    assert dto.achieved_on == date(2026, 6, 24)
    dto = evaluate(goal(85), [meas(10, 80), meas(20, 84)])
    assert dto.direction == "bulk" and dto.achieved is False


def test_evaluate_target_equal_baseline_is_achieved_without_direction():
    dto = evaluate(goal(80), [meas(5, 82), meas(10, 80), meas(20, 79)])
    # baseline = 80 (dia 10); 1ª medida com peso exatamente 80 também é o dia 10
    assert dto.direction is None and dto.achieved is True
    assert dto.achieved_on == date(2026, 6, 10)


def test_evaluate_target_equal_baseline_falls_back_to_baseline_date():
    # 1ª medida exata == alvo existe sempre quando o baseline == alvo, então o caso de
    # fallback só ocorre se nenhuma medida bater (impossível); aqui só confirma o ramo comum.
    dto = evaluate(goal(80), [meas(10, 80)])
    assert dto.achieved_on == date(2026, 6, 10)


def test_evaluate_baseline_ignores_measurements_after_goal_creation():
    # medidas: dia 10 (80), dia 16 (70, depois da criação). baseline = dia 10.
    dto = evaluate(goal(72), [meas(10, 80), meas(16, 70)])
    assert dto.start_weight_kg == 80 and dto.current_weight_kg == 70
    assert dto.direction == "cut" and dto.achieved_on == date(2026, 6, 16)


def test_evaluate_baseline_is_first_measurement_when_all_are_after_creation():
    dto = evaluate(goal(70), [meas(20, 80), meas(25, 78)])
    assert dto.start_weight_kg == 80  # a 1ª de todas
    assert dto.direction == "cut" and dto.achieved is False


def test_evaluate_measurement_on_creation_day_counts_as_baseline():
    dto = evaluate(goal(70), [meas(15, 80), meas(20, 75)])
    assert dto.start_weight_kg == 80


def test_evaluate_current_is_latest_measurement():
    dto = evaluate(goal(90), [meas(1, 80), meas(2, 81), meas(3, 79)])
    assert dto.current_weight_kg == 79


def test_created_at_is_serialized_as_utc_instant():
    dto = evaluate(goal(70, datetime(2026, 11, 22, 12, 0, 0, 123456)), [])
    assert dto.model_dump(by_alias=True, mode="json")["createdAt"] == "2026-11-22T12:00:00.123456Z"
