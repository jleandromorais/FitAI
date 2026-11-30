"""Schemas de /body-measurements, /body-photos e /body-weight-goals (camelCase, como no Spring)."""

from datetime import date, datetime
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, Field, field_serializer, field_validator

from app.core.clock import today_utc
from app.schemas.workout import CamelModel, NotBlank


def _past_or_present(value: date) -> date:
    if value > today_utc():
        raise ValueError("deve ser uma data passada ou atual")
    return value


PastOrPresentDate = Annotated[date, AfterValidator(_past_or_present)]

# Java: `^https://.+` com matches() (o `.` não casa quebras de linha).
_HTTPS_URL = r"^https://[^\n\r\u0085  ]+$"


# --- Medidas ---


class BodyMeasurementRequest(CamelModel):
    weight_kg: float = Field(ge=20.0, le=500.0)
    height_cm: float | None = Field(default=None, ge=50.0, le=260.0)
    body_fat_pct: float | None = Field(default=None, ge=1.0, le=70.0)
    measured_at: PastOrPresentDate
    note: str | None = Field(default=None, max_length=280)

    @field_validator("note")
    @classmethod
    def _trim_note(cls, value: str | None) -> str | None:
        # Tamanho conferido no texto cru (como o @Size); depois trim e vazio vira null.
        if value is None:
            return None
        value = value.strip()
        return value or None

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "weightKg": 78.4,
                "heightCm": 178,
                "bodyFatPct": 16.5,
                "measuredAt": "2026-11-22",
                "note": "em jejum",
            }
        },
    )


class BodyMeasurementDto(CamelModel):
    id: int
    measured_at: date
    weight_kg: float
    height_cm: float | None
    body_fat_pct: float | None
    note: str | None


# --- Fotos ---


class BodyPhotoRequest(CamelModel):
    muscle_group: Annotated[NotBlank, Field(max_length=50)]
    photo_url: str = Field(max_length=2048, pattern=_HTTPS_URL)
    captured_at: PastOrPresentDate

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "muscleGroup": "Peitoral",
                "photoUrl": "https://storage.example.com/fotos/abc.jpg",
                "capturedAt": "2026-11-22",
            }
        },
    )


class BodyPhotoDto(CamelModel):
    id: int
    muscle_group: str
    photo_url: str
    captured_at: date


# --- Metas de peso ---


class BodyWeightGoalRequest(CamelModel):
    target_weight_kg: float = Field(ge=20.0, le=500.0)
    target_date: date | None = None

    @field_validator("target_date")
    @classmethod
    def _future_or_present(cls, value: date | None) -> date | None:
        if value is not None and value < today_utc():
            raise ValueError("deve ser uma data atual ou futura")
        return value

    model_config = ConfigDict(
        json_schema_extra={"example": {"targetWeightKg": 75, "targetDate": "2027-03-01"}},
    )


class BodyWeightGoalDto(CamelModel):
    """Campos gravados mais os derivados das medidas (nunca gravados)."""

    id: int
    target_weight_kg: float
    target_date: date | None
    created_at: datetime  # instante UTC, serializado com "Z"
    start_weight_kg: float | None = None
    current_weight_kg: float | None = None
    direction: str | None = None  # "cut" | "bulk" | null
    achieved: bool = False
    achieved_on: date | None = None

    @field_serializer("created_at")
    def _serialize_created_at(self, value: datetime) -> str:
        return value.isoformat() + "Z"
