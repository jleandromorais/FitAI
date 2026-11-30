"""Relógio da aplicação (D11): UTC, injetável para testar streak e datas."""

from collections.abc import Callable
from datetime import date, datetime

from app.core.security import utcnow

Clock = Callable[[], datetime]


def today_utc() -> date:
    """Data de hoje em UTC, usada nas validações PastOrPresent/FutureOrPresent."""
    return utcnow().date()
