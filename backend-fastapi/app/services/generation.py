"""Geração de treino por IA (equivale ao `WorkoutGenerationService` do Spring).

O backend só enfileira: cria o job, publica o pedido no Kafka e o worker Node (inalterado,
D15) chama a Groq e devolve o resultado por outro tópico, aplicado em `handle_result`.
"""

import logging
from datetime import timedelta

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import Clock
from app.core.database import SessionLocal
from app.core.exceptions import NotFoundError, TooManyRequestsError
from app.core.security import utcnow
from app.messaging.generation import RequestPublisher
from app.models.job import WorkoutGenerationJob
from app.models.user import User
from app.repositories.generation import GenerationJobRepository
from app.schemas.generation import (
    JOB_STATUSES,
    GeneratedWorkout,
    WorkoutGenerationJobDto,
    WorkoutGenerationRequest,
    WorkoutGenerationRequestedEvent,
    WorkoutGenerationResultEvent,
    dumps_compact,
    workouts_to_json,
)

log = logging.getLogger(__name__)

NOT_FOUND_MESSAGE = "Job de geração de treino não encontrado."
QUOTA_MESSAGE = "Limite de gerações de treino atingido. Tente novamente mais tarde."
PUBLISH_FAILURE_MESSAGE = "Não foi possível iniciar a geração de treino. Tente novamente."

# Cota por usuário: cada job vira uma chamada paga à Groq no worker. Janela deslizante
# contada no banco, como no Spring (não é o rate limit por IP do /auth).
MAX_JOBS_PER_WINDOW = 10
RATE_LIMIT_WINDOW = timedelta(hours=1)
QUOTA_RETRY_AFTER_SECONDS = 3600

_workouts_adapter = TypeAdapter(list[GeneratedWorkout] | None)


def read_workouts(result_json: str | None) -> list[GeneratedWorkout] | None:
    """`readWorkouts` do Spring: vazio, `null` ou JSON corrompido viram `None` (com log)."""
    if result_json is None or not result_json.strip():
        return None
    try:
        return _workouts_adapter.validate_json(result_json)
    except ValidationError as e:
        log.warning("Falha ao desserializar result_json de job de geração: erro=%s", e)
        return None


def to_dto(job: WorkoutGenerationJob) -> WorkoutGenerationJobDto:
    return WorkoutGenerationJobDto(
        id=job.id,
        status=job.status,
        workouts=read_workouts(job.result_json) if job.status == "DONE" else None,
        error_message=job.error_message if job.status == "FAILED" else None,
    )


class GenerationService:
    def __init__(self, db: AsyncSession, publisher: RequestPublisher, clock: Clock):
        self.db = db
        self.repo = GenerationJobRepository(db)
        self.publisher = publisher
        self.clock = clock

    async def enqueue(self, req: WorkoutGenerationRequest, user: User) -> WorkoutGenerationJobDto:
        """Cria o job PENDING, publica o pedido e devolve o DTO (a rota responde 202).

        D16: o commit vem **antes** da publicação (o Spring publica dentro da transação, o que
        abre uma corrida se o worker responder antes do commit). Se a publicação falhar, o job
        vira FAILED numa segunda transação e a resposta continua 202 (D18 sem Kafka).
        """
        now = self.clock()
        recent = await self.repo.count_created_after(user.id, now - RATE_LIMIT_WINDOW)
        if recent >= MAX_JOBS_PER_WINDOW:
            log.warning(
                "Cota de geração de treino excedida: email=%s, jobs na última hora=%s",
                user.email,
                recent,
            )
            raise TooManyRequestsError(QUOTA_MESSAGE, retry_after=QUOTA_RETRY_AFTER_SECONDS)

        job = await self.repo.add(
            WorkoutGenerationJob(
                user_id=user.id,
                status="PENDING",
                request_params=dumps_compact(req.model_dump(by_alias=True)),
                created_at=now,
                updated_at=now,
            )
        )
        await self.db.commit()

        event = WorkoutGenerationRequestedEvent(
            job_id=job.id,
            user_email=user.email,
            level=req.level,
            goal=req.goal,
            days=req.days,
            equipment=req.equipment,
            duration=req.duration,
            requested_at=self.clock(),
        )
        try:
            published = await self.publisher.publish(event)
        except Exception:  # o contrato é devolver False, mas uma falha não pode virar 500
            log.warning("Publisher lançou exceção: jobId=%s", job.id, exc_info=True)
            published = False

        if not published:
            log.warning(
                "Publicação falhou, marcando job como FAILED: jobId=%s, email=%s",
                job.id,
                user.email,
            )
            job.status = "FAILED"
            job.error_message = PUBLISH_FAILURE_MESSAGE
            job.updated_at = self.clock()
            await self.db.commit()

        log.info(
            "Job de geração enfileirado: jobId=%s, email=%s, status=%s",
            job.id,
            user.email,
            job.status,
        )
        return to_dto(job)

    async def get_status(self, job_id: int, user: User) -> WorkoutGenerationJobDto:
        """Polling do frontend. Inexistente e de outro usuário são o mesmo 404."""
        job = await self.repo.get_for_user(job_id, user.id)
        if job is None:
            log.warning("Job de geração não encontrado: id=%s, email=%s", job_id, user.email)
            raise NotFoundError(NOT_FOUND_MESSAGE)
        return to_dto(job)


# --- Resultado do worker (consumer do tópico fitai.workout-generation-result) ---

_PAYLOAD_LOG_LIMIT = 500


def _preview(raw: bytes | str | None) -> str:
    text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    return text[:_PAYLOAD_LOG_LIMIT]


async def handle_result(
    raw: bytes | str | None,
    *,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
    clock: Clock = utcnow,
) -> None:
    """Aplica um resultado do worker ao job. **Nunca lança exceção**: é chamado pelo loop do
    consumer, e uma mensagem ruim não pode derrubá-lo (listener + handleResult do Spring).

    Ramos: JSON malformado, job inexistente, `userEmail` diferente do dono (D17: descarta,
    o Spring aplicaria) e status desconhecido só logam e descartam. DONE grava os treinos e
    limpa o erro; FAILED grava o erro e limpa os treinos; PENDING/PROCESSING só trocam o
    status (o `JobStatus.valueOf` do Spring aceita os quatro).
    """
    try:
        if raw is None:
            log.warning("Resultado de geração vazio (tombstone), descartado")
            return
        try:
            event = WorkoutGenerationResultEvent.model_validate_json(raw)
        except (ValidationError, ValueError) as e:
            log.warning(
                "Falha ao desserializar resultado de geração, mensagem descartada: "
                "erro=%s, payload=%s",
                e.errors()[0]["msg"] if isinstance(e, ValidationError) else e,
                _preview(raw),
            )
            return
        await _apply_result(event, session_factory, clock)
    except Exception:
        log.warning("Erro inesperado ao processar resultado de geração", exc_info=True)


async def _apply_result(
    event: WorkoutGenerationResultEvent,
    session_factory: async_sessionmaker[AsyncSession],
    clock: Clock,
) -> None:
    if event.job_id is None:
        log.warning("Resultado de geração sem jobId, descartado")
        return

    async with session_factory() as db:
        found = await GenerationJobRepository(db).get_with_owner_email(
            event.job_id, for_update=True
        )
        if found is None:
            log.warning("Resultado de geração para job inexistente: jobId=%s", event.job_id)
            return
        job, owner_email = found

        if owner_email != event.user_email:
            # D17: o Spring só loga e aplica mesmo assim; aqui o resultado é descartado.
            log.warning(
                "userEmail do resultado não bate com o dono do job, descartado: "
                "jobId=%s, dono=%s, eventoUserEmail=%s",
                event.job_id,
                owner_email,
                event.user_email,
            )
            return

        if event.status not in JOB_STATUSES:
            log.warning(
                "Status desconhecido em resultado de geração: jobId=%s, status=%s",
                event.job_id,
                event.status,
            )
            return

        job.status = event.status
        if event.status == "DONE":
            job.result_json = workouts_to_json(event.workouts)
            job.error_message = None
        elif event.status == "FAILED":
            job.error_message = event.error_message
            job.result_json = None
        job.updated_at = clock()
        await db.commit()
        log.info("Job de geração atualizado: jobId=%s, status=%s", event.job_id, event.status)
