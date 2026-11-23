"""Schemas de GET /workouts/progress."""

from app.schemas.workout import CamelModel


class ExerciseProgressDto(CamelModel):
    name: str
    muscle: str | None
    current_weight: float
    prev_weight: float
    delta: float
    total_sets: int
    volume: float
    suggestion: str | None  # "subir_carga" | "manter_carga" | null


class ProgressDto(CamelModel):
    total_volume: float
    total_sets_completed: int
    total_workouts: int
    volume_per_workout: list[float]
    workout_labels: list[str]
    exercises: list[ExerciseProgressDto]
    current_streak: int
