from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Workout(Base):
    __tablename__ = "workouts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    code: Mapped[str] = mapped_column(String(2))
    schedule: Mapped[str | None] = mapped_column(String(255))

    tags: Mapped[list["WorkoutTag"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )
    exercises: Mapped[list["Exercise"]] = relationship(
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Exercise.position",
    )


class WorkoutTag(Base):
    """Tabela `workout_tags` (coleção de strings no JPA, sem PK no Spring).

    Mapeada com PK composta (workout_id, tag) só no ORM; o DDL do Alembic
    segue idêntico ao do Spring (sem PK).
    """

    __tablename__ = "workout_tags"

    workout_id: Mapped[int] = mapped_column(
        ForeignKey("workouts.id", ondelete="CASCADE"), primary_key=True
    )
    tag: Mapped[str] = mapped_column(String(255), primary_key=True)


class Exercise(Base):
    __tablename__ = "exercises"

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey("workouts.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(255))
    muscle: Mapped[str | None] = mapped_column(String(255))
    rest_seconds: Mapped[int | None] = mapped_column(Integer)
    position: Mapped[int | None] = mapped_column(Integer)

    sets: Mapped[list["SetData"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True, order_by="SetData.position"
    )


class SetData(Base):
    __tablename__ = "set_data"

    id: Mapped[int] = mapped_column(primary_key=True)
    exercise_id: Mapped[int] = mapped_column(ForeignKey("exercises.id", ondelete="CASCADE"))
    reps: Mapped[int | None] = mapped_column(Integer)
    weight: Mapped[float | None] = mapped_column(Float)
    done: Mapped[bool | None] = mapped_column(Boolean)
    prev: Mapped[float | None] = mapped_column(Float)
    position: Mapped[int | None] = mapped_column(Integer)


class WorkoutSession(Base):
    """Histórico real: uma linha por sessão executada (fonte de volume total e streak)."""

    __tablename__ = "workout_sessions"
    __table_args__ = (Index("idx_workout_sessions_user_date", "user_id", "executed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[int] = mapped_column(ForeignKey("workouts.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    executed_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    sets_completed: Mapped[int | None] = mapped_column(Integer)
    total_volume: Mapped[float | None] = mapped_column(Float)
