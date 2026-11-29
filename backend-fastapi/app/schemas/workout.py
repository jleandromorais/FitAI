"""Schemas de /workouts. JSON em camelCase como no Spring; campos nulos saem como `null`."""

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("não pode estar em branco")
    return value


NotBlank = Annotated[str, AfterValidator(_not_blank)]

# Tetos de tamanho (M9). O Spring não limita, e o frontend também não (exercícios e séries são
# adicionados sem teto, as tags vêm de 6 opções, o textarea de notas não tem maxLength); os
# valores são folgados para não recusar nada que um treino real use, só payloads abusivos.
MAX_EXERCISES = 50
MAX_SETS_PER_EXERCISE = 20
MAX_TAGS = 20
MAX_NOTES_CHARS = 2000


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class SetDataDto(CamelModel):
    id: int | None = None
    reps: int | None = Field(default=None, ge=0)
    weight: float | None = Field(default=None, ge=0)
    done: bool | None = None
    prev: float | None = None


class ExerciseDto(CamelModel):
    id: int | None = None
    name: Annotated[NotBlank, Field(max_length=255)]
    muscle: str | None = Field(default=None, max_length=255)
    rest_seconds: int | None = None
    sets: list[SetDataDto] | None = None


class ExerciseRequestDto(ExerciseDto):
    """`ExerciseDto` de entrada: mesmo JSON, com teto de séries (M9). A resposta continua usando
    `ExerciseDto` sem teto, para um treino antigo nunca virar 500 na leitura."""

    sets: list[SetDataDto] | None = Field(default=None, max_length=MAX_SETS_PER_EXERCISE)


class WorkoutRequest(CamelModel):
    name: Annotated[NotBlank, Field(max_length=255)]
    code: Annotated[NotBlank, Field(max_length=2)]
    schedule: str | None = Field(default=None, max_length=255)
    tags: list[Annotated[str, Field(max_length=255)]] | None = Field(
        default=None, max_length=MAX_TAGS
    )
    exercises: list[ExerciseRequestDto] | None = Field(default=None, max_length=MAX_EXERCISES)

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "name": "Peito e tríceps",
                "code": "A",
                "schedule": "seg, qui",
                "tags": ["força"],
                "exercises": [
                    {
                        "name": "Supino reto",
                        "muscle": "Peito",
                        "restSeconds": 90,
                        "sets": [{"reps": 10, "weight": 60, "done": False, "prev": 55}],
                    }
                ],
            }
        },
    )


class WorkoutDto(CamelModel):
    id: int
    name: str
    code: str
    schedule: str | None
    tags: list[str]
    exercises: list[ExerciseDto]
    duration: int
    total_sets: int
    volume: float
    last_done: str | None = None


class SetSessionDto(CamelModel):
    set_index: int | None = None
    weight: float | None = Field(default=None, ge=0)
    reps: int | None = Field(default=None, ge=0)
    done: bool | None = None


class ExerciseSessionDto(CamelModel):
    exercise_id: int
    sets: list[SetSessionDto] = Field(max_length=MAX_SETS_PER_EXERCISE)


class SessionRequest(CamelModel):
    duration_minutes: int | None = None
    # Aceito e ignorado, como no Spring; o teto só evita aceitar um corpo gigante à toa (M9).
    notes: str | None = Field(default=None, max_length=MAX_NOTES_CHARS)
    exercises: list[ExerciseSessionDto] = Field(max_length=MAX_EXERCISES)

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        json_schema_extra={
            "example": {
                "durationMinutes": 45,
                "exercises": [
                    {
                        "exerciseId": 1,
                        "sets": [{"setIndex": 0, "weight": 62.5, "reps": 10, "done": True}],
                    }
                ],
            }
        },
    )


class SessionResponse(CamelModel):
    sets_completed: int
    total_volume: float
    duration_minutes: int


class SessionHistoryDto(CamelModel):
    workout_id: int
    workout_name: str
    workout_code: str
    executed_at: datetime
    duration_minutes: int | None
    sets_completed: int | None
    total_volume: float | None
