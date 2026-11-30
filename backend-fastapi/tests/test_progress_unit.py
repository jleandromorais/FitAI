"""Cálculos puros do progresso: sugestão, schedule, streak (relógio injetado) e agregação."""

import logging
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.services.progress import (
    build_progress,
    compute_current_streak,
    compute_suggestion,
    parse_scheduled_days,
)

SEG, TER, QUA, QUI, SEX, SAB, DOM = range(7)
TODAY = date(2026, 11, 25)  # quarta-feira
assert TODAY.weekday() == QUA


# --- compute_suggestion ---


@pytest.mark.parametrize(
    ("current", "prev", "all_done", "expected"),
    [
        (60, 0, True, None),  # sem peso anterior: sem sinal, mesmo com tudo feito
        (60, 0, False, None),  # maxPrev <= 0 vence o ramo "manter"
        (60, 60, True, "subir_carga"),
        (60.005, 60, True, "subir_carga"),  # dentro da tolerância de 0.01
        (60, 60, False, "manter_carga"),
        (62.5, 60, False, "manter_carga"),
        (62.5, 60, True, None),  # já evoluiu e fez tudo: nada a sugerir
        (50, 60, True, None),  # nunca sugere reduzir
        (50, 60, False, "manter_carga"),
        (60.02, 60, True, None),  # fora da tolerância
    ],
)
def test_compute_suggestion(current, prev, all_done, expected):
    assert compute_suggestion(current, prev, all_done) == expected


# --- parse_scheduled_days ---


def parse(*schedules):
    return parse_scheduled_days(enumerate(schedules, start=1))


def test_parse_accepts_commas_dots_and_spaces():
    assert parse("seg, qui") == {SEG, QUI}
    assert parse("Seg · Qui") == {SEG, QUI}
    assert parse("seg qui sex") == {SEG, QUI, SEX}
    assert parse("seg,qui") == {SEG, QUI}


def test_parse_handles_case_and_accent():
    assert parse("Sáb") == {SAB}
    assert parse("SÁB, DOM") == {SAB, DOM}
    assert parse("ter · QUA") == {TER, QUA}


def test_parse_merges_workouts_and_ignores_empty_or_null():
    assert parse("seg", None, "", "  ", "qui") == {SEG, QUI}
    assert parse() == set()


def test_parse_ignores_unknown_token_with_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.progress"):
        assert parse("seg, xyz, segunda") == {SEG}
    assert "xyz" in caplog.text and "segunda" in caplog.text


# --- compute_current_streak (hoje = quarta-feira 2026-11-25) ---


def d(days_ago: int) -> date:
    return TODAY - timedelta(days=days_ago)


def test_streak_zero_without_schedule_even_with_sessions():
    assert compute_current_streak(set(), {d(0), d(1)}, TODAY) == 0


def test_streak_counts_consecutive_scheduled_days_skipping_others():
    # agenda seg/qua/sex. Hoje (qua), seg (-2) e sex passada (-5) treinados; ter e qui pulados.
    assert compute_current_streak({SEG, QUA, SEX}, {d(0), d(2), d(5)}, TODAY) == 3


def test_streak_today_without_session_does_not_break():
    # hoje (qua) agendada e sem sessão; seg (-2) e sex (-5) treinadas
    assert compute_current_streak({SEG, QUA, SEX}, {d(2), d(5)}, TODAY) == 2


def test_streak_today_scheduled_and_trained_counts():
    assert compute_current_streak({QUA}, {d(0)}, TODAY) == 1


def test_streak_missed_scheduled_day_in_the_past_breaks():
    # agenda seg/qua/sex; hoje treinou, seg (-2) perdida, sex passada (-5) treinada
    assert compute_current_streak({SEG, QUA, SEX}, {d(0), d(5)}, TODAY) == 1


def test_streak_yesterday_scheduled_and_missed_is_zero():
    assert compute_current_streak({TER}, set(), TODAY) == 0
    assert compute_current_streak({TER}, {d(8)}, TODAY) == 0  # ter anterior (-8): ter (-1) quebrou


def test_streak_today_not_scheduled_starts_from_last_scheduled_day():
    # agenda ter; hoje é quarta (fora do schedule), terça (-1) treinada, terça anterior (-8) também
    assert compute_current_streak({TER}, {d(1), d(8)}, TODAY) == 2


def test_streak_sessions_on_unscheduled_days_do_not_count():
    assert compute_current_streak({SEG}, {d(0), d(1)}, TODAY) == 0  # seg (-2) sem sessão


def test_streak_uses_full_history_beyond_90_days():
    weeks = 20  # 20 semanas de terças consecutivas (140 dias)
    trained = {d(1 + 7 * i) for i in range(weeks)}
    assert compute_current_streak({TER}, trained, TODAY) == weeks


def test_streak_is_bounded_by_3650_days():
    # agenda todos os dias, treinados 4000 dias seguidos: limite de segurança do Spring
    trained = {d(i) for i in range(4000)}
    assert compute_current_streak(set(range(7)), trained, TODAY) == 3650


def test_streak_depends_only_on_injected_today():
    trained = {date(2026, 11, 23)}  # segunda
    assert compute_current_streak({SEG}, trained, date(2026, 11, 23)) == 1
    assert compute_current_streak({SEG}, trained, date(2026, 11, 30)) == 1  # seg 30 sem sessão
    assert compute_current_streak({SEG}, trained, date(2026, 12, 8)) == 0  # seg 7 quebrou


# --- build_progress ---


def sset(weight=None, reps=None, done=None, prev=None):
    return SimpleNamespace(weight=weight, reps=reps, done=done, prev=prev)


def exercise(name, sets, muscle=None):
    return SimpleNamespace(name=name, muscle=muscle, sets=sets)


def workout(id, name, exercises, schedule=None):
    return SimpleNamespace(id=id, name=name, schedule=schedule, exercises=exercises)


def test_build_progress_empty_user():
    p = build_progress([], [], TODAY)
    assert p.model_dump() == {
        "total_volume": 0.0,
        "total_sets_completed": 0,
        "total_workouts": 0,
        "volume_per_workout": [],
        "workout_labels": [],
        "exercises": [],
        "current_streak": 0,
    }


def test_build_progress_totals_come_from_sessions_not_set_data():
    w = workout(1, "A", [exercise("Supino", [sset(100, 10, True, 90)])])
    sessions = [(d(10), 3, 1000.04), (d(5), 3, 1000.04), (d(1), 2, None)]
    p = build_progress([w], sessions, TODAY)
    assert p.total_volume == 2000.1  # round1(2000.08)
    assert p.total_sets_completed == 8
    assert p.volume_per_workout == [1000.0]  # só as séries feitas do treino atual


def test_build_progress_exercise_fields_and_rounding():
    sets = [sset(60, 10, True, 55), sset(62.5, 8, True, 57.5), sset(None, None, False, None)]
    p = build_progress([workout(1, "A", [exercise("Supino", sets, "Peito")])], [], TODAY)
    ex = p.exercises[0]
    assert (ex.name, ex.muscle) == ("Supino", "Peito")
    assert (ex.current_weight, ex.prev_weight, ex.delta) == (62.5, 57.5, 5.0)
    assert ex.total_sets == 3  # todas as cadastradas
    assert ex.volume == 1100.0  # 600 + 500; a série não feita não conta
    assert ex.suggestion == "manter_carga"  # faltou uma série


def test_build_progress_delta_uses_half_up_rounding():
    # 0.25 de ganho: o round() do Python daria 0.2, o Math.round do Java dá 0.3
    sets = [sset(10.25, 1, True, 10.0)]
    ex = build_progress([workout(1, "A", [exercise("X", sets)])], [], TODAY).exercises[0]
    assert ex.delta == 0.3


def test_build_progress_merges_same_name_case_insensitive_keeping_higher_weight():
    w1 = workout(1, "A", [exercise("Supino", [sset(60, 10, True, 50)], "Peito")])
    w2 = workout(2, "B", [exercise("SUPINO", [sset(80, 5, True, 70)], "Peitoral")])
    p = build_progress([w1, w2], [], TODAY)
    assert len(p.exercises) == 1
    assert (p.exercises[0].name, p.exercises[0].current_weight) == ("SUPINO", 80)
    assert p.volume_per_workout == [600.0, 400.0] and p.workout_labels == ["A", "B"]


def test_build_progress_equal_weight_does_not_replace_existing():
    w1 = workout(1, "A", [exercise("Supino", [sset(60, 10, True, 50)], "Peito")])
    w2 = workout(2, "B", [exercise("supino", [sset(60, 5, True, 40)], "Outro")])
    ex = build_progress([w1, w2], [], TODAY).exercises[0]
    assert (ex.name, ex.muscle, ex.prev_weight) == ("Supino", "Peito", 50)


def test_build_progress_sorted_by_delta_desc_with_stable_ties():
    exs = [
        exercise("A", [sset(61, 1, True, 60)]),  # delta 1
        exercise("B", [sset(70, 1, True, 60)]),  # delta 10
        exercise("C", [sset(61, 1, True, 60)]),  # delta 1 (empata com A, vem depois)
        exercise("D", [sset(50, 1, True, 60)]),  # delta -10
    ]
    p = build_progress([workout(1, "W", exs)], [], TODAY)
    assert [e.name for e in p.exercises] == ["B", "A", "C", "D"]


def test_build_progress_suggestion_cases():
    exs = [
        exercise("Sem prev", [sset(60, 10, True, None)]),
        exercise("Igual e completo", [sset(60, 10, True, 60), sset(60, 10, True, 60)]),
        exercise("Igual e incompleto", [sset(60, 10, True, 60), sset(60, 10, False, 60)]),
        exercise("Evoluiu e completo", [sset(65, 10, True, 60)]),
    ]
    by_name = {
        e.name: e.suggestion for e in build_progress([workout(1, "W", exs)], [], TODAY).exercises
    }
    assert by_name == {
        "Sem prev": None,
        "Igual e completo": "subir_carga",
        "Igual e incompleto": "manter_carga",
        "Evoluiu e completo": None,
    }


def test_build_progress_streak_uses_schedule_and_session_dates():
    w = workout(1, "A", [], schedule="Seg · Qua")
    sessions = [(d(0), 1, 1.0), (d(2), 1, 1.0)]  # hoje (qua) e segunda (-2)
    assert build_progress([w], sessions, TODAY).current_streak == 2
