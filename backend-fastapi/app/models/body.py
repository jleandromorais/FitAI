from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, ForeignKey, Index, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class BodyPhoto(Base):
    __tablename__ = "body_photos"
    __table_args__ = (Index("idx_body_photos_user_date", "user_id", "captured_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    muscle_group: Mapped[str] = mapped_column(String(50))
    photo_url: Mapped[str] = mapped_column(Text)
    captured_at: Mapped[date] = mapped_column(Date, server_default=text("CURRENT_DATE"))


class BodyMeasurement(Base):
    __tablename__ = "body_measurements"
    __table_args__ = (Index("idx_body_measurements_user_date", "user_id", "measured_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    measured_at: Mapped[date] = mapped_column(Date, server_default=text("CURRENT_DATE"))
    weight_kg: Mapped[float] = mapped_column(Float)
    height_cm: Mapped[float | None] = mapped_column(Float)
    body_fat_pct: Mapped[float | None] = mapped_column(Float)
    note: Mapped[str | None] = mapped_column(String(280))


class BodyWeightGoal(Base):
    """`Meta atingida` nunca é coluna: é derivada das medidas reais na leitura."""

    __tablename__ = "body_weight_goals"
    __table_args__ = (Index("idx_body_weight_goals_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    target_weight_kg: Mapped[float] = mapped_column(Float)
    target_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
