"""Medidas, fotos e metas de peso (equivale a BodyMeasurement/BodyPhoto/BodyWeightGoalService)."""

import logging
from collections.abc import Callable, Sequence
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock
from app.core.exceptions import NotFoundError
from app.models.body import BodyMeasurement, BodyPhoto, BodyWeightGoal
from app.models.user import User
from app.repositories.body import GoalRepository, MeasurementRepository, PhotoRepository
from app.schemas.body import (
    BodyMeasurementDto,
    BodyMeasurementRequest,
    BodyPhotoDto,
    BodyPhotoRequest,
    BodyWeightGoalDto,
    BodyWeightGoalRequest,
)

log = logging.getLogger(__name__)


def measurement_to_dto(m: BodyMeasurement) -> BodyMeasurementDto:
    return BodyMeasurementDto(
        id=m.id,
        measured_at=m.measured_at,
        weight_kg=m.weight_kg,
        height_cm=m.height_cm,
        body_fat_pct=m.body_fat_pct,
        note=m.note,
    )


def photo_to_dto(p: BodyPhoto) -> BodyPhotoDto:
    return BodyPhotoDto(
        id=p.id, muscle_group=p.muscle_group, photo_url=p.photo_url, captured_at=p.captured_at
    )


# --- Meta de peso: derivada na leitura, nunca gravada (DESIGN.md, "Regra da Honestidade") ---


def _first_crossing(
    measurements_asc: Sequence[BodyMeasurement], crosses: Callable[[BodyMeasurement], bool]
) -> date | None:
    """Data da 1ª medida (a de menor data) que cruza o alvo."""
    for m in measurements_asc:
        if crosses(m):
            return m.measured_at
    return None


def evaluate(
    goal: BodyWeightGoal, measurements_asc: Sequence[BodyMeasurement]
) -> BodyWeightGoalDto:
    """Deriva o DTO da meta a partir das medidas do usuário (ordem crescente de data).

    Função pura, sem I/O. Reproduz `BodyWeightGoalService.evaluate` do Spring, inclusive a
    comparação exata de floats (`target == baseline`, `peso == alvo`).

    - Sem medidas: só os campos crus, derivados nulos e `achieved = False`.
    - baseline: peso da medida mais recente com data <= data de criação da meta (UTC); se não
      houver, a primeira medida de todas.
    - alvo == baseline: atingida, sem direção. alvo < baseline: "cut" (peso <= alvo);
      alvo > baseline: "bulk" (peso >= alvo). `achieved_on` é a data da 1ª medida que cruza.
    """
    dto = BodyWeightGoalDto(
        id=goal.id,
        target_weight_kg=goal.target_weight_kg,
        target_date=goal.target_date,
        created_at=goal.created_at,
    )
    if not measurements_asc:
        return dto

    target = goal.target_weight_kg
    current = measurements_asc[-1].weight_kg

    goal_date = goal.created_at.date()
    candidates = [m for m in measurements_asc if m.measured_at <= goal_date]
    anchor = candidates[-1] if candidates else measurements_asc[0]
    baseline = anchor.weight_kg

    dto.start_weight_kg = baseline
    dto.current_weight_kg = current

    if target == baseline:
        on = _first_crossing(measurements_asc, lambda m: m.weight_kg == target)
        dto.achieved = True
        dto.achieved_on = on if on is not None else anchor.measured_at
        return dto

    cutting = target < baseline
    dto.direction = "cut" if cutting else "bulk"
    if cutting:
        achieved_on = _first_crossing(measurements_asc, lambda m: m.weight_kg <= target)
    else:
        achieved_on = _first_crossing(measurements_asc, lambda m: m.weight_kg >= target)
    dto.achieved = achieved_on is not None
    dto.achieved_on = achieved_on
    return dto


# --- Serviços ---


class MeasurementService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = MeasurementRepository(db)

    async def save(self, req: BodyMeasurementRequest, user: User) -> BodyMeasurementDto:
        log.info("Salvando medida corporal: email=%s measuredAt=%s", user.email, req.measured_at)
        m = await self.repo.add(
            BodyMeasurement(
                user_id=user.id,
                measured_at=req.measured_at,
                weight_kg=req.weight_kg,
                height_cm=req.height_cm,
                body_fat_pct=req.body_fat_pct,
                note=req.note,
            )
        )
        await self.db.commit()
        return measurement_to_dto(m)

    async def list_all(self, user: User) -> list[BodyMeasurementDto]:
        return [measurement_to_dto(m) for m in await self.repo.list_desc(user.id)]

    async def delete(self, measurement_id: int, user: User) -> None:
        log.info("Deletando medida corporal: id=%s email=%s", measurement_id, user.email)
        m = await self.repo.get_for_user(measurement_id, user.id)
        if m is None:
            raise NotFoundError("Medida não encontrada.")
        await self.repo.delete(m)
        await self.db.commit()


class PhotoService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = PhotoRepository(db)

    async def save(self, req: BodyPhotoRequest, user: User) -> BodyPhotoDto:
        log.info("Salvando foto de evolução: email=%s muscleGroup=%s", user.email, req.muscle_group)
        # trim: um espaço a mais na ponta não pode virar outro grupo para o filtro.
        p = await self.repo.add(
            BodyPhoto(
                user_id=user.id,
                muscle_group=req.muscle_group.strip(),
                photo_url=req.photo_url,
                captured_at=req.captured_at,
            )
        )
        await self.db.commit()
        return photo_to_dto(p)

    async def list_all(self, user: User, muscle_group: str | None) -> list[BodyPhotoDto]:
        # nulo ou em branco = sem filtro
        group = muscle_group.strip() if muscle_group and muscle_group.strip() else None
        return [photo_to_dto(p) for p in await self.repo.list_desc(user.id, group)]

    async def delete(self, photo_id: int, user: User) -> None:
        log.info("Deletando foto de evolução: id=%s email=%s", photo_id, user.email)
        p = await self.repo.get_for_user(photo_id, user.id)
        if p is None:
            raise NotFoundError("Foto não encontrada.")
        await self.repo.delete(p)
        await self.db.commit()


class GoalService:
    def __init__(self, db: AsyncSession, clock: Clock):
        self.db = db
        self.clock = clock
        self.repo = GoalRepository(db)
        self.measurements = MeasurementRepository(db)

    async def _measurements_asc(self, user: User) -> list[BodyMeasurement]:
        return list(reversed(await self.measurements.list_desc(user.id)))

    async def save(self, req: BodyWeightGoalRequest, user: User) -> BodyWeightGoalDto:
        log.info("Salvando meta de peso: email=%s target=%s", user.email, req.target_weight_kg)
        goal = await self.repo.add(
            BodyWeightGoal(
                user_id=user.id,
                target_weight_kg=req.target_weight_kg,
                target_date=req.target_date,
                created_at=self.clock(),  # UTC sem fuso (D11)
            )
        )
        await self.db.commit()
        return evaluate(goal, await self._measurements_asc(user))

    async def list_all(self, user: User) -> list[BodyWeightGoalDto]:
        measurements = await self._measurements_asc(user)
        return [evaluate(g, measurements) for g in await self.repo.list_desc(user.id)]

    async def delete(self, goal_id: int, user: User) -> None:
        log.info("Deletando meta de peso: id=%s email=%s", goal_id, user.email)
        g = await self.repo.get_for_user(goal_id, user.id)
        if g is None:
            raise NotFoundError("Meta não encontrada.")
        await self.repo.delete(g)
        await self.db.commit()
