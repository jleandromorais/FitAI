"""Progresso, sugestão de carga e streak (getProgress, computeSuggestion e streak do Spring).

As funções de cálculo são puras (sem I/O) e o relógio entra por parâmetro, para testar sem
depender da data real. Estatísticas globais vêm de `WorkoutSession`, nunca de `SetData`
(ARCHITECTURE.md).
"""

import logging
import math
import re
from collections.abc import Iterable, Sequence
from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.numbers import round1
from app.models.user import User
from app.models.workout import Workout
from app.repositories.workout import SessionRepository, WorkoutRepository
from app.schemas.progress import ExerciseProgressDto, ProgressDto

log = logging.getLogger(__name__)

STREAK_MAX_DAYS = 3650  # limite de segurança, como no Spring

# Segunda = 0 (date.weekday()). Chave já sem acento e em minúsculas.
DAY_ABBREVIATIONS = {"seg": 0, "ter": 1, "qua": 2, "qui": 3, "sex": 4, "sab": 5, "dom": 6}

# Java: split("[,·\\s]+"), com \s só ASCII (o \s do `re` também casaria espaços Unicode).
_SCHEDULE_SPLIT = re.compile("[,·\t\n\x0b\f\r ]+")
# Java String.trim() remove tudo até U+0020.
_JAVA_TRIM = "".join(chr(i) for i in range(0x21))


def compute_suggestion(max_current: float, max_prev: float, completed_all_sets: bool) -> str | None:
    """Sugestão de progressão. Nunca sugere reduzir carga (não há dado para isso).

    `max_prev <= 0` tem prioridade: sem um segundo ponto de comparação não há sinal. A tolerância
    de 0.01 existe porque o delta mostrado já é arredondado a 1 casa.
    """
    if max_prev <= 0:
        return None
    if completed_all_sets and abs(max_current - max_prev) < 0.01:
        return "subir_carga"
    if not completed_all_sets:
        return "manter_carga"
    return None


def parse_scheduled_days(schedules: Iterable[tuple[int, str | None]]) -> set[int]:
    """Dias da semana (segunda = 0) a partir do `schedule` livre dos treinos.

    Recebe pares (id do treino, schedule). Separadores: vírgula, `·` e espaços. Token desconhecido
    é ignorado com `warning`.
    """
    days: set[int] = set()
    for workout_id, schedule in schedules:
        if schedule is None:
            continue
        for token in _SCHEDULE_SPLIT.split(schedule):
            key = token.strip(_JAVA_TRIM).lower().replace("á", "a")
            if not key:
                continue
            day = DAY_ABBREVIATIONS.get(key)
            if day is None:
                log.warning(
                    "Dia da semana não reconhecido em schedule: token=%r workoutId=%s",
                    token,
                    workout_id,
                )
            else:
                days.add(day)
    return days


def compute_current_streak(scheduled_days: set[int], trained_dates: set[date], today: date) -> int:
    """Dias agendados consecutivos com sessão, andando de `today` para trás.

    Dia fora do schedule é pulado (não conta nem quebra). Dia agendado com sessão soma 1. Hoje
    agendado e ainda sem sessão não quebra (o dia não acabou). Dia agendado no passado sem sessão
    quebra. Usa todo o histórico, sem janela de datas.
    """
    if not scheduled_days:
        return 0
    streak = 0
    cursor = today
    for _ in range(STREAK_MAX_DAYS):
        if cursor.weekday() not in scheduled_days:
            cursor -= timedelta(days=1)
            continue
        if cursor in trained_dates:
            streak += 1
            cursor -= timedelta(days=1)
        elif cursor == today:
            cursor -= timedelta(days=1)
        else:
            break
    return streak


def build_progress(
    workouts: Sequence[Workout],
    sessions: Sequence[tuple[date, int | None, float | None]],
    today: date,
) -> ProgressDto:
    """Monta o ProgressDto. `workouts` na ordem de id crescente (D13), com exercícios e séries.

    `sessions` são tuplas (data da sessão, séries feitas, volume) do usuário.
    """
    # Globais: da tabela de sessões. math.fsum aproxima o DoubleStream.sum() (Kahan) do Java.
    total_volume = round1(math.fsum(v if v is not None else 0.0 for _, _, v in sessions))
    total_sets_completed = sum(c if c is not None else 0 for _, c, _ in sessions)

    volume_per_workout: list[float] = []
    workout_labels: list[str] = []
    by_name: dict[str, ExerciseProgressDto] = {}  # chave: nome em minúsculas; mantém a ordem

    for w in workouts:
        workout_volume = 0.0
        for ex in w.exercises:
            max_current = 0.0
            max_prev = 0.0
            exercise_volume = 0.0
            completed_all = True
            for s in ex.sets:
                curr = s.weight if s.weight is not None else 0.0
                prev = s.prev if s.prev is not None else 0.0
                reps = s.reps if s.reps is not None else 0
                max_current = max(max_current, curr)
                max_prev = max(max_prev, prev)
                if s.done is True:
                    workout_volume += curr * reps
                    exercise_volume += curr * reps
                else:
                    completed_all = False

            key = ex.name.lower()
            existing = by_name.get(key)
            # só troca quando o novo currentWeight é estritamente maior
            if existing is None or max_current > existing.current_weight:
                by_name[key] = ExerciseProgressDto(
                    name=ex.name,
                    muscle=ex.muscle,
                    current_weight=max_current,
                    prev_weight=max_prev,
                    delta=round1(max_current - max_prev),
                    total_sets=len(ex.sets),
                    volume=round1(exercise_volume),
                    suggestion=compute_suggestion(max_current, max_prev, completed_all),
                )
        volume_per_workout.append(round1(workout_volume))
        workout_labels.append(w.name)

    # delta decrescente; reverse=True preserva a ordem original dos empates (sort estável)
    exercises = sorted(by_name.values(), key=lambda e: e.delta, reverse=True)

    scheduled = parse_scheduled_days((w.id, w.schedule) for w in workouts)
    streak = compute_current_streak(scheduled, {d for d, _, _ in sessions}, today)

    return ProgressDto(
        total_volume=total_volume,
        total_sets_completed=total_sets_completed,
        total_workouts=len(workouts),
        volume_per_workout=volume_per_workout,
        workout_labels=workout_labels,
        exercises=exercises,
        current_streak=streak,
    )


class ProgressService:
    def __init__(self, db: AsyncSession, clock: Clock):
        self.workouts = WorkoutRepository(db)
        self.sessions = SessionRepository(db)
        self.clock = clock

    async def get_progress(self, user: User) -> ProgressDto:
        workouts = await self.workouts.list_by_user(user.id)  # order_by id (D13)
        sessions = await self.sessions.list_for_progress(user.id)
        return build_progress(workouts, sessions, self.clock().date())
