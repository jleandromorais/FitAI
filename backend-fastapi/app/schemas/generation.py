"""Schemas da geração de treino por IA (passo 5).

Espelha `WorkoutGenerationRequest`, `WorkoutGenerationJobDto` e os records
`WorkoutGenerationRequestedEvent`/`WorkoutGenerationResultEvent` do Spring, e o JSON que o
worker Node (`worker/src/consumer.js`) lê e produz. Os nomes de campo dos eventos têm que ser
idênticos aos do Spring: o worker não muda (D15) e uma divergência quebraria em silêncio.
"""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from pydantic.alias_generators import to_camel

# --- Pedido (HTTP) ---

# Listas fechadas iguais aos @Pattern do Spring. O Java usa String.matches (texto inteiro),
# então "4 dias extras" é recusado; aqui a comparação é por igualdade exata com o conjunto.
LEVELS = ("Iniciante", "Intermediário", "Avançado")
GOALS = ("Hipertrofia", "Força", "Resistência", "Emagrecimento")
DAYS = ("3 dias", "4 dias", "5 dias", "6 dias")  # regex "[3-6] dias"
EQUIPMENT = ("Academia completa", "Halteres + barra", "Apenas peso corporal")
DURATIONS = ("30 min", "45 min", "60 min", "90 min")

BLANK_MESSAGE = "não pode estar em branco"  # mesma mensagem do NotBlank do passo 3


def _closed_list(allowed: tuple[str, ...], message: str) -> Callable[[Any], str]:
    """@NotBlank + @Pattern: ausente/branco usa a mensagem do NotBlank; fora da lista, a do
    Pattern. Defesa contra injeção de texto no prompt que o worker monta para a Groq."""

    def check(value: Any) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            raise ValueError(BLANK_MESSAGE)
        if not isinstance(value, str) or value not in allowed:
            raise ValueError(message)
        return value

    return check


def _closed_field(allowed: tuple[str, ...], message: str, description: str) -> Any:
    return Annotated[
        str,
        BeforeValidator(_closed_list(allowed, message)),
        Field(
            default=None,
            validate_default=True,  # campo ausente cai no validador e vira 400 com fields
            description=description,
            json_schema_extra={"enum": list(allowed)},
        ),
    ]


Level = _closed_field(LEVELS, "Nível inválido.", "Nível de experiência")
Goal = _closed_field(GOALS, "Objetivo inválido.", "Objetivo do treino")
Days = _closed_field(DAYS, "Dias inválidos.", "Dias de treino por semana")
Equipment = _closed_field(EQUIPMENT, "Equipamento inválido.", "Equipamento disponível")
Duration = _closed_field(DURATIONS, "Duração inválida.", "Duração de cada sessão")


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkoutGenerationRequest(CamelModel):
    """Os 5 chips da tela `ai-gen` do frontend. A ordem dos campos é a do DTO Java (vale para o
    `request_params` gravado no banco)."""

    level: Level
    goal: Goal
    days: Days
    equipment: Equipment
    duration: Duration

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "level": "Intermediário",
                "goal": "Hipertrofia",
                "days": "4 dias",
                "equipment": "Academia completa",
                "duration": "60 min",
            }
        },
    )


# --- Treinos gerados (resultado do worker) ---
# Mesmo formato de WorkoutRequest/ExerciseDto/SetDataDto do Spring, mas SEM as validações de
# entrada (o listener do Spring desserializa com Jackson e não roda Bean Validation). Campos
# extras vindos da Groq são ignorados (ver desvios no plano.md).


class GeneratedSet(CamelModel):
    id: int | None = None
    reps: int | None = None
    weight: float | None = None
    done: bool | None = None
    prev: float | None = None


class GeneratedExercise(CamelModel):
    id: int | None = None
    name: str | None = None
    muscle: str | None = None
    rest_seconds: int | None = None
    sets: list[GeneratedSet] | None = None


class GeneratedWorkout(CamelModel):
    name: str | None = None
    code: str | None = None
    schedule: str | None = None
    tags: list[str] | None = None
    exercises: list[GeneratedExercise] | None = None


# --- Resposta HTTP ---

JOB_STATUSES = ("PENDING", "PROCESSING", "DONE", "FAILED")  # enum JobStatus do Spring


class WorkoutGenerationJobDto(CamelModel):
    """`workouts` só em DONE e `errorMessage` só em FAILED; fora disso, `null`."""

    id: int
    status: str = Field(description="PENDING, PROCESSING, DONE ou FAILED")
    workouts: list[GeneratedWorkout] | None = None
    error_message: str | None = None

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "example": {"id": 42, "status": "PENDING", "workouts": None, "errorMessage": None}
        },
    )


# --- Eventos Kafka ---


def _iso_instant(value: datetime) -> str:
    """Instant do Java em ISO-8601 com `Z` (UTC)."""
    if value.tzinfo is not None:
        value = value.astimezone(UTC).replace(tzinfo=None)
    return value.isoformat() + "Z"


def dumps_compact(value: Any) -> str:
    """JSON compacto e com acentos em UTF-8, como o ObjectMapper do Spring escreve."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class WorkoutGenerationRequestedEvent(CamelModel):
    """Tópico `fitai.workout-generation-requested`, chave = `jobId` em texto."""

    job_id: int
    user_email: str
    level: str
    goal: str
    days: str
    equipment: str
    duration: str
    requested_at: datetime

    def to_json(self) -> str:
        data = self.model_dump(by_alias=True)
        data["requestedAt"] = _iso_instant(self.requested_at)
        return dumps_compact(data)


class WorkoutGenerationResultEvent(CamelModel):
    """Tópico `fitai.workout-generation-result`, produzido pelo worker com `JSON.stringify`.

    Tudo opcional, como no record Java: quem decide o que fazer com campos ausentes é o
    `handle_result` (job inexistente, status desconhecido etc.).
    """

    job_id: int | None = None
    user_email: str | None = None
    status: str | None = None
    workouts: list[GeneratedWorkout] | None = None
    error_message: str | None = None
    completed_at: datetime | None = None


def workouts_to_json(workouts: list[GeneratedWorkout] | None) -> str:
    """Valor de `result_json`: a lista no formato do WorkoutRequest, nulos incluídos.

    `None` vira `"null"`, como o `writeValueAsString(null)` do Spring.
    """
    if workouts is None:
        return "null"
    return dumps_compact([w.model_dump(by_alias=True) for w in workouts])
