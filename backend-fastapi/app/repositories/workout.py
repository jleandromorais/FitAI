from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.workout import Exercise, Workout, WorkoutSession

# Sem selectinload, acessar tags/exercises/sets fora do await dá MissingGreenlet.
_EAGER = (
    selectinload(Workout.tags),
    selectinload(Workout.exercises).selectinload(Exercise.sets),
)


class WorkoutRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_by_user(self, user_id: int) -> list[Workout]:
        result = await self.db.execute(
            select(Workout).where(Workout.user_id == user_id).options(*_EAGER).order_by(Workout.id)
        )
        return list(result.scalars().all())

    async def get_for_user(self, workout_id: int, user_id: int) -> Workout | None:
        """Treino do usuário ou None (inexistente e de outro usuário são indistinguíveis)."""
        result = await self.db.execute(
            select(Workout)
            .where(Workout.id == workout_id, Workout.user_id == user_id)
            .options(*_EAGER)
        )
        return result.scalar_one_or_none()

    async def add(self, workout: Workout) -> Workout:
        self.db.add(workout)
        await self.db.flush()
        return workout

    async def delete(self, workout: Workout) -> None:
        await self.db.delete(workout)
        await self.db.flush()


class SessionRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, session: WorkoutSession) -> WorkoutSession:
        self.db.add(session)
        await self.db.flush()
        return session

    async def recent_by_user(
        self, user_id: int, since: datetime
    ) -> list[tuple[WorkoutSession, Workout]]:
        """Sessões do usuário com executed_at > since, mais recentes primeiro."""
        result = await self.db.execute(
            select(WorkoutSession, Workout)
            .join(Workout, Workout.id == WorkoutSession.workout_id)
            .where(WorkoutSession.user_id == user_id, WorkoutSession.executed_at > since)
            .order_by(WorkoutSession.executed_at.desc(), WorkoutSession.id.desc())
        )
        return [(s, w) for s, w in result.all()]

    async def list_for_progress(self, user_id: int) -> list[tuple[date, int | None, float | None]]:
        """Todas as sessões do usuário (sem janela): (dia, séries feitas, volume)."""
        result = await self.db.execute(
            select(
                WorkoutSession.executed_at,
                WorkoutSession.sets_completed,
                WorkoutSession.total_volume,
            ).where(WorkoutSession.user_id == user_id)
        )
        return [(executed_at.date(), sets, volume) for executed_at, sets, volume in result.all()]
