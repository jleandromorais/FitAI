"""Jobs de geração de treino. O filtro por usuário vai sempre na própria query."""

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.job import WorkoutGenerationJob
from app.models.user import User


class GenerationJobRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, job: WorkoutGenerationJob) -> WorkoutGenerationJob:
        self.db.add(job)
        await self.db.flush()
        return job

    async def get_for_user(self, job_id: int, user_id: int) -> WorkoutGenerationJob | None:
        """`findByIdAndUserEmail` do Spring: job de outro usuário = inexistente (404)."""
        result = await self.db.execute(
            select(WorkoutGenerationJob).where(
                WorkoutGenerationJob.id == job_id, WorkoutGenerationJob.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def get_with_owner_email(
        self, job_id: int, *, for_update: bool = False
    ) -> tuple[WorkoutGenerationJob, str] | None:
        """Job e e-mail do dono, para o consumer conferir o `userEmail` do evento (D17)."""
        stmt = (
            select(WorkoutGenerationJob, User.email)
            .join(User, User.id == WorkoutGenerationJob.user_id)
            .where(WorkoutGenerationJob.id == job_id)
        )
        if for_update:
            stmt = stmt.with_for_update(of=WorkoutGenerationJob)
        row = (await self.db.execute(stmt)).one_or_none()
        return (row[0], row[1]) if row else None

    async def count_created_after(self, user_id: int, threshold: datetime) -> int:
        """`countByUserEmailAndCreatedAtAfter`: estritamente depois de `threshold`, no banco
        (vale entre instâncias e sobrevive a restart)."""
        result = await self.db.execute(
            select(func.count())
            .select_from(WorkoutGenerationJob)
            .where(
                WorkoutGenerationJob.user_id == user_id,
                WorkoutGenerationJob.created_at > threshold,
            )
        )
        return int(result.scalar_one())
