from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_clock, get_current_user
from app.core.clock import Clock
from app.core.database import get_db
from app.messaging.generation import RequestPublisher, get_request_publisher
from app.models.user import User
from app.schemas.auth import ErrorResponse
from app.schemas.generation import WorkoutGenerationJobDto, WorkoutGenerationRequest
from app.services.generation import NOT_FOUND_MESSAGE, GenerationService

router = APIRouter(
    prefix="/workout-generation-jobs",
    tags=["workout-generation"],
    responses={
        400: {"model": ErrorResponse, "description": "Dados inválidos"},
        401: {"model": ErrorResponse, "description": "Não autenticado"},
    },
)

# Acima de int64 o Postgres estouraria (500); aqui vira 400 de validação.
JobId = Annotated[int, Path(le=9223372036854775807, description="Id do job")]


def get_generation_service(
    db: AsyncSession = Depends(get_db),
    publisher: RequestPublisher = Depends(get_request_publisher),
    clock: Clock = Depends(get_clock),
) -> GenerationService:
    return GenerationService(db, publisher, clock)


@router.post(
    "",
    status_code=202,
    response_model=WorkoutGenerationJobDto,
    summary="Enfileira uma geração de treino por IA",
    description=(
        "Cria o job e publica o pedido para o worker. Responde **202** com o job `PENDING`; "
        "o resultado chega de forma assíncrona e é consultado em `GET /{id}`. Se o pedido não "
        "puder ser publicado (Kafka fora do ar ou não configurado), o job já volta `FAILED`, "
        "ainda com 202. Cota: 10 jobs por usuário por hora."
    ),
    responses={
        429: {
            "model": ErrorResponse,
            "description": "Cota de gerações atingida (header `Retry-After: 3600`)",
        }
    },
)
async def enqueue(
    body: WorkoutGenerationRequest,
    user: User = Depends(get_current_user),
    service: GenerationService = Depends(get_generation_service),
) -> WorkoutGenerationJobDto:
    return await service.enqueue(body, user)


@router.get(
    "/{job_id}",
    response_model=WorkoutGenerationJobDto,
    summary="Consulta o status de um job (polling)",
    description=(
        "`workouts` só vem preenchido em `DONE` e `errorMessage` só em `FAILED`. "
        "Job de outro usuário responde 404, igual a um inexistente."
    ),
    responses={404: {"model": ErrorResponse, "description": NOT_FOUND_MESSAGE}},
)
async def get_status(
    job_id: JobId,
    user: User = Depends(get_current_user),
    service: GenerationService = Depends(get_generation_service),
) -> WorkoutGenerationJobDto:
    return await service.get_status(job_id, user)
