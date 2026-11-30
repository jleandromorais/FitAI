from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_clock, get_current_user
from app.core.clock import Clock
from app.core.database import get_db
from app.models.user import User
from app.schemas.auth import ErrorResponse
from app.schemas.body import (
    BodyMeasurementDto,
    BodyMeasurementRequest,
    BodyPhotoDto,
    BodyPhotoRequest,
    BodyWeightGoalDto,
    BodyWeightGoalRequest,
)
from app.services.body import GoalService, MeasurementService, PhotoService

_COMMON = {
    400: {"model": ErrorResponse, "description": "Dados inválidos"},
    401: {"model": ErrorResponse, "description": "Não autenticado"},
}
# Acima de int64 o Postgres estouraria (500); aqui vira 400 de validação.
ItemId = Annotated[int, Path(le=9223372036854775807, description="Id do registro")]

measurements_router = APIRouter(
    prefix="/body-measurements", tags=["body-measurements"], responses=_COMMON
)
photos_router = APIRouter(prefix="/body-photos", tags=["body-photos"], responses=_COMMON)
goals_router = APIRouter(prefix="/body-weight-goals", tags=["body-weight-goals"], responses=_COMMON)


def _not_found(message: str) -> dict:
    return {404: {"model": ErrorResponse, "description": message}}


# --- Medidas ---


def get_measurement_service(db: AsyncSession = Depends(get_db)) -> MeasurementService:
    return MeasurementService(db)


@measurements_router.post(
    "", status_code=201, response_model=BodyMeasurementDto, summary="Registra uma medida"
)
async def create_measurement(
    body: BodyMeasurementRequest,
    user: User = Depends(get_current_user),
    service: MeasurementService = Depends(get_measurement_service),
) -> BodyMeasurementDto:
    return await service.save(body, user)


@measurements_router.get(
    "",
    response_model=list[BodyMeasurementDto],
    summary="Lista as medidas (data de medição decrescente)",
)
async def list_measurements(
    user: User = Depends(get_current_user),
    service: MeasurementService = Depends(get_measurement_service),
) -> list[BodyMeasurementDto]:
    return await service.list_all(user)


@measurements_router.delete(
    "/{measurement_id}",
    status_code=204,
    summary="Apaga uma medida",
    responses=_not_found("Medida não encontrada."),
)
async def delete_measurement(
    measurement_id: ItemId,
    user: User = Depends(get_current_user),
    service: MeasurementService = Depends(get_measurement_service),
) -> Response:
    await service.delete(measurement_id, user)
    return Response(status_code=204)


# --- Fotos ---


def get_photo_service(db: AsyncSession = Depends(get_db)) -> PhotoService:
    return PhotoService(db)


@photos_router.post(
    "",
    status_code=201,
    response_model=BodyPhotoDto,
    summary="Registra uma foto de evolução",
    description="O upload da imagem é do frontend (storage externo); aqui só guarda a URL https.",
)
async def create_photo(
    body: BodyPhotoRequest,
    user: User = Depends(get_current_user),
    service: PhotoService = Depends(get_photo_service),
) -> BodyPhotoDto:
    return await service.save(body, user)


@photos_router.get(
    "",
    response_model=list[BodyPhotoDto],
    summary="Lista as fotos (data de captura decrescente)",
)
async def list_photos(
    muscle_group: Annotated[
        str | None,
        Query(
            alias="muscleGroup",
            description="Filtro opcional, sem diferenciar maiúsculas; vazio = sem filtro",
        ),
    ] = None,
    user: User = Depends(get_current_user),
    service: PhotoService = Depends(get_photo_service),
) -> list[BodyPhotoDto]:
    return await service.list_all(user, muscle_group)


@photos_router.delete(
    "/{photo_id}",
    status_code=204,
    summary="Apaga uma foto",
    responses=_not_found("Foto não encontrada."),
)
async def delete_photo(
    photo_id: ItemId,
    user: User = Depends(get_current_user),
    service: PhotoService = Depends(get_photo_service),
) -> Response:
    await service.delete(photo_id, user)
    return Response(status_code=204)


# --- Metas de peso ---


def get_goal_service(
    db: AsyncSession = Depends(get_db), clock: Clock = Depends(get_clock)
) -> GoalService:
    return GoalService(db, clock)


@goals_router.post(
    "",
    status_code=201,
    response_model=BodyWeightGoalDto,
    summary="Cria uma meta de peso",
    description="`achieved`, `direction` e demais derivados são calculados na leitura.",
)
async def create_goal(
    body: BodyWeightGoalRequest,
    user: User = Depends(get_current_user),
    service: GoalService = Depends(get_goal_service),
) -> BodyWeightGoalDto:
    return await service.save(body, user)


@goals_router.get(
    "",
    response_model=list[BodyWeightGoalDto],
    summary="Lista as metas (mais recentes primeiro), com os derivados",
)
async def list_goals(
    user: User = Depends(get_current_user),
    service: GoalService = Depends(get_goal_service),
) -> list[BodyWeightGoalDto]:
    return await service.list_all(user)


@goals_router.delete(
    "/{goal_id}",
    status_code=204,
    summary="Apaga uma meta",
    responses=_not_found("Meta não encontrada."),
)
async def delete_goal(
    goal_id: ItemId,
    user: User = Depends(get_current_user),
    service: GoalService = Depends(get_goal_service),
) -> Response:
    await service.delete(goal_id, user)
    return Response(status_code=204)
