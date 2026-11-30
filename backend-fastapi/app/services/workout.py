"""Regras de /workouts e das sessões (equivale ao WorkoutService do Spring, sem progress/streak)."""

import logging
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.core.numbers import round1
from app.core.security import utcnow
from app.messaging.audit import AuditPublisher
from app.models.user import User
from app.models.workout import Exercise, SetData, Workout, WorkoutSession, WorkoutTag
from app.repositories.workout import SessionRepository, WorkoutRepository
from app.schemas.workout import (
    ExerciseDto,
    SessionHistoryDto,
    SessionRequest,
    SessionResponse,
    SetDataDto,
    WorkoutDto,
    WorkoutRequest,
)

log = logging.getLogger(__name__)

MINUTES_PER_SET = 3  # estimativa do Spring: duration = totalSets * 3
NOT_FOUND = "Treino não encontrado."


def to_dto(w: Workout) -> WorkoutDto:
    """Monta o WorkoutDto com os campos calculados. Exige tags/exercises/sets já carregados."""
    exercises = [
        ExerciseDto(
            id=e.id,
            name=e.name,
            muscle=e.muscle,
            rest_seconds=e.rest_seconds,
            sets=[
                SetDataDto(id=s.id, reps=s.reps, weight=s.weight, done=s.done, prev=s.prev)
                for s in e.sets
            ],
        )
        for e in w.exercises
    ]
    all_sets = [s for e in w.exercises for s in e.sets]
    total_sets = len(all_sets)
    volume = sum((s.weight or 0.0) * (s.reps or 0) for s in all_sets)
    return WorkoutDto(
        id=w.id,
        name=w.name,
        code=w.code,
        schedule=w.schedule,
        tags=[t.tag for t in w.tags],
        exercises=exercises,
        duration=total_sets * MINUTES_PER_SET,
        total_sets=total_sets,
        volume=round1(volume),
        last_done=None,  # o Spring nunca preenche (D8)
    )


def _build_exercises(req: WorkoutRequest) -> list[Exercise]:
    """Exercícios e séries novos, com `position` 0-based pelo índice na lista."""
    exercises = []
    for ex_pos, e in enumerate(req.exercises or []):
        exercise = Exercise(
            name=e.name, muscle=e.muscle, rest_seconds=e.rest_seconds, position=ex_pos
        )
        exercise.sets = [
            SetData(
                reps=s.reps,
                weight=s.weight,
                done=s.done is True,  # null vira false
                prev=s.prev,
                position=set_pos,
            )
            for set_pos, s in enumerate(e.sets or [])
        ]
        exercises.append(exercise)
    return exercises


def _unique_tags(req: WorkoutRequest) -> list[str]:
    # A PK composta do ORM (workout_id, tag) não admite repetição.
    return list(dict.fromkeys(req.tags or []))


class WorkoutService:
    def __init__(self, db: AsyncSession, audit: AuditPublisher):
        self.db = db
        self.audit = audit
        self.workouts = WorkoutRepository(db)
        self.sessions = SessionRepository(db)

    async def _get_or_404(self, workout_id: int, user: User) -> Workout:
        workout = await self.workouts.get_for_user(workout_id, user.id)
        if workout is None:
            log.warning("Treino não encontrado: id=%s email=%s", workout_id, user.email)
            raise NotFoundError(NOT_FOUND)
        return workout

    async def list_all(self, user: User) -> list[WorkoutDto]:
        return [to_dto(w) for w in await self.workouts.list_by_user(user.id)]

    async def get(self, workout_id: int, user: User) -> WorkoutDto:
        return to_dto(await self._get_or_404(workout_id, user))

    async def create(self, req: WorkoutRequest, user: User) -> WorkoutDto:
        workout = Workout(user_id=user.id, name=req.name, code=req.code, schedule=req.schedule)
        workout.tags = [WorkoutTag(tag=t) for t in _unique_tags(req)]
        workout.exercises = _build_exercises(req)
        await self.workouts.add(workout)
        await self.db.commit()
        dto = to_dto(workout)
        await self.audit.publish("workout.created", user.email, {"workoutId": dto.id})
        return dto

    async def update(self, workout_id: int, req: WorkoutRequest, user: User) -> WorkoutDto:
        """Substitui tudo: exercícios e séries antigos são apagados e recriados (ids novos)."""
        workout = await self._get_or_404(workout_id, user)
        workout.name = req.name
        workout.code = req.code
        workout.schedule = req.schedule

        existing = {t.tag: t for t in workout.tags}
        workout.tags = [existing.get(t) or WorkoutTag(tag=t) for t in _unique_tags(req)]

        workout.exercises = _build_exercises(req)
        await self.db.flush()
        await self.db.commit()
        return to_dto(workout)

    async def delete(self, workout_id: int, user: User) -> None:
        workout = await self._get_or_404(workout_id, user)
        await self.workouts.delete(workout)
        await self.db.commit()
        await self.audit.publish("workout.deleted", user.email, {"workoutId": workout_id})

    async def save_session(
        self, workout_id: int, req: SessionRequest, user: User
    ) -> SessionResponse:
        workout = await self._get_or_404(workout_id, user)
        by_id = {e.id: e for e in workout.exercises}

        sets_completed = 0
        total_volume = 0.0
        for ex_req in req.exercises:
            exercise = by_id.get(ex_req.exercise_id)
            if exercise is None:
                log.warning(
                    "Sessão: exerciseId=%s não pertence ao treino %s; ignorado",
                    ex_req.exercise_id,
                    workout_id,
                )
                continue
            for set_req in ex_req.sets:
                idx = set_req.set_index
                if idx is None or idx < 0 or idx >= len(exercise.sets):
                    log.warning(
                        "Sessão: setIndex=%s inválido no exercício %s; ignorado",
                        idx,
                        exercise.id,
                    )
                    continue
                s = exercise.sets[idx]
                s.prev = s.weight  # peso anterior, mesmo que a requisição não traga peso
                if set_req.weight is not None:
                    s.weight = set_req.weight
                if set_req.reps is not None:
                    s.reps = set_req.reps
                s.done = set_req.done is True
                if s.done:
                    sets_completed += 1
                    total_volume += (s.weight or 0.0) * (s.reps or 0)

        total_volume = round1(total_volume)
        duration = req.duration_minutes if req.duration_minutes is not None else 0
        await self.sessions.add(
            WorkoutSession(
                workout_id=workout.id,
                user_id=user.id,
                executed_at=utcnow(),  # UTC sem fuso (D7)
                duration_minutes=duration,
                sets_completed=sets_completed,
                total_volume=total_volume,
            )
        )
        await self.db.commit()
        await self.audit.publish(
            "workout.session_completed",
            user.email,
            {"workoutId": workout_id, "setsCompleted": sets_completed, "totalVolume": total_volume},
        )
        return SessionResponse(
            sets_completed=sets_completed, total_volume=total_volume, duration_minutes=duration
        )

    async def recent_sessions(self, user: User, days: int) -> list[SessionHistoryDto]:
        since = utcnow() - timedelta(days=days)
        rows = await self.sessions.recent_by_user(user.id, since)
        return [
            SessionHistoryDto(
                workout_id=w.id,
                workout_name=w.name,
                workout_code=w.code,
                executed_at=s.executed_at,
                duration_minutes=s.duration_minutes,
                sets_completed=s.sets_completed,
                total_volume=s.total_volume,
            )
            for s, w in rows
        ]
