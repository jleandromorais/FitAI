"""Repositórios de medidas, fotos e metas. O filtro por usuário sempre vai na própria query."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.body import BodyMeasurement, BodyPhoto, BodyWeightGoal


class MeasurementRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, m: BodyMeasurement) -> BodyMeasurement:
        self.db.add(m)
        await self.db.flush()
        return m

    async def list_desc(self, user_id: int) -> list[BodyMeasurement]:
        """measured_at decrescente; o id desempata para a ordem ser determinística."""
        result = await self.db.execute(
            select(BodyMeasurement)
            .where(BodyMeasurement.user_id == user_id)
            .order_by(BodyMeasurement.measured_at.desc(), BodyMeasurement.id.desc())
        )
        return list(result.scalars().all())

    async def get_for_user(self, measurement_id: int, user_id: int) -> BodyMeasurement | None:
        result = await self.db.execute(
            select(BodyMeasurement).where(
                BodyMeasurement.id == measurement_id, BodyMeasurement.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def delete(self, m: BodyMeasurement) -> None:
        await self.db.delete(m)
        await self.db.flush()


class PhotoRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, p: BodyPhoto) -> BodyPhoto:
        self.db.add(p)
        await self.db.flush()
        return p

    async def list_desc(self, user_id: int, muscle_group: str | None) -> list[BodyPhoto]:
        """captured_at decrescente; `muscle_group` (se vier) casa sem diferenciar maiúsculas."""
        stmt = select(BodyPhoto).where(BodyPhoto.user_id == user_id)
        if muscle_group is not None:
            stmt = stmt.where(func.upper(BodyPhoto.muscle_group) == func.upper(muscle_group))
        result = await self.db.execute(
            stmt.order_by(BodyPhoto.captured_at.desc(), BodyPhoto.id.desc())
        )
        return list(result.scalars().all())

    async def get_for_user(self, photo_id: int, user_id: int) -> BodyPhoto | None:
        result = await self.db.execute(
            select(BodyPhoto).where(BodyPhoto.id == photo_id, BodyPhoto.user_id == user_id)
        )
        return result.scalar_one_or_none()

    async def delete(self, p: BodyPhoto) -> None:
        await self.db.delete(p)
        await self.db.flush()


class GoalRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def add(self, g: BodyWeightGoal) -> BodyWeightGoal:
        self.db.add(g)
        await self.db.flush()
        return g

    async def list_desc(self, user_id: int) -> list[BodyWeightGoal]:
        result = await self.db.execute(
            select(BodyWeightGoal)
            .where(BodyWeightGoal.user_id == user_id)
            .order_by(BodyWeightGoal.created_at.desc(), BodyWeightGoal.id.desc())
        )
        return list(result.scalars().all())

    async def get_for_user(self, goal_id: int, user_id: int) -> BodyWeightGoal | None:
        result = await self.db.execute(
            select(BodyWeightGoal).where(
                BodyWeightGoal.id == goal_id, BodyWeightGoal.user_id == user_id
            )
        )
        return result.scalar_one_or_none()

    async def delete(self, g: BodyWeightGoal) -> None:
        await self.db.delete(g)
        await self.db.flush()
