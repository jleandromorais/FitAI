from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_clock, get_current_user
from app.core.clock import Clock
from app.core.database import get_db
from app.messaging.audit import AuditPublisher, get_audit_publisher
from app.models.user import User
from app.schemas.auth import ErrorResponse
from app.schemas.progress import ProgressDto
from app.schemas.workout import (
    SessionHistoryDto,
    SessionRequest,
    SessionResponse,
    WorkoutDto,
    WorkoutRequest,
)
from app.services.progress import ProgressService
from app.services.workout import WorkoutService

router = APIRouter(
    prefix="/workouts",
    tags=["workouts"],
    responses={
        400: {"model": ErrorResponse, "description": "Dados inválidos"},
        401: {"model": ErrorResponse, "description": "Não autenticado"},
    },
)

NotFound = {404: {"model": ErrorResponse, "description": "Treino não encontrado."}}
# Acima de int64 o Postgres estouraria (500); aqui vira 400 de validação.
WorkoutId = Annotated[int, Path(le=9223372036854775807, description="Id do treino")]


def get_workout_service(
    db: AsyncSession = Depends(get_db),
    audit: AuditPublisher = Depends(get_audit_publisher),
) -> WorkoutService:
    return WorkoutService(db, audit)


@router.get("", response_model=list[WorkoutDto], summary="Lista os treinos do usuário")
async def list_workouts(
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> list[WorkoutDto]:
    return await service.list_all(user)


# Registrada ANTES de /{id}, senão "progress" seria lido como id (400 de validação).
@router.get(
    "/progress",
    response_model=ProgressDto,
    summary="Progresso, sugestão de carga e streak",
    description=(
        "`totalVolume` e `totalSetsCompleted` somam as sessões (`WorkoutSession`); "
        "`volumePerWorkout` e `exercises` vêm das séries feitas de cada treino (por id crescente). "
        "`currentStreak` conta dias agendados consecutivos com sessão (dia em UTC)."
    ),
)
async def get_progress(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> ProgressDto:
    return await ProgressService(db, clock).get_progress(user)


# Registrada ANTES de /{id}, senão "sessions" seria lido como id.
@router.get(
    "/sessions/recent",
    response_model=list[SessionHistoryDto],
    summary="Sessões recentes (mais recentes primeiro)",
)
async def recent_sessions(
    days: Annotated[int, Query(ge=1, le=3650, description="Janela em dias")] = 30,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> list[SessionHistoryDto]:
    return await service.recent_sessions(user, days)


@router.get(
    "/{workout_id}",
    response_model=WorkoutDto,
    summary="Busca um treino do usuário",
    responses=NotFound,
)
async def get_workout(
    workout_id: WorkoutId,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> WorkoutDto:
    return await service.get(workout_id, user)


@router.post("", response_model=WorkoutDto, summary="Cria um treino (200, como no Spring)")
async def create_workout(
    body: WorkoutRequest,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> WorkoutDto:
    return await service.create(body, user)


@router.put(
    "/{workout_id}",
    response_model=WorkoutDto,
    summary="Substitui o treino",
    description="Substitui tudo. Exercícios e séries são recriados: **os ids mudam**.",
    responses=NotFound,
)
async def update_workout(
    workout_id: WorkoutId,
    body: WorkoutRequest,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> WorkoutDto:
    return await service.update(workout_id, body, user)


@router.delete(
    "/{workout_id}",
    status_code=204,
    summary="Apaga o treino (e exercícios, séries, tags e sessões)",
    responses=NotFound,
)
async def delete_workout(
    workout_id: WorkoutId,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> Response:
    await service.delete(workout_id, user)
    return Response(status_code=204)


@router.post(
    "/{workout_id}/session",
    response_model=SessionResponse,
    summary="Registra a sessão executada",
    responses=NotFound,
)
async def save_session(
    workout_id: WorkoutId,
    body: SessionRequest,
    user: User = Depends(get_current_user),
    service: WorkoutService = Depends(get_workout_service),
) -> SessionResponse:
    return await service.save_session(workout_id, body, user)
