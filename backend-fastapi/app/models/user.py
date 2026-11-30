from datetime import datetime

from sqlalchemy import DateTime, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password: Mapped[str | None] = mapped_column(String(255))
    google_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    # TIMESTAMP sem tz, igual ao schema Spring (Instant).
    refresh_token: Mapped[str | None] = mapped_column(String(512))
    refresh_token_expiry: Mapped[datetime | None] = mapped_column(DateTime)
    reset_token: Mapped[str | None] = mapped_column(String(512))
    reset_token_expiry: Mapped[datetime | None] = mapped_column(DateTime)
    # Só no FastAPI (migration 0002, M3): vai no claim `ver` do JWT; incrementar invalida
    # todos os access tokens já emitidos (reset de senha e logout).
    token_version: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
