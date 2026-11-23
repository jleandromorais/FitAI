"""Auditoria de eventos (D3). Hoje só loga; o producer Kafka real entra no passo 5."""

import logging
from datetime import UTC, datetime
from typing import Any, Protocol

log = logging.getLogger("fitai.audit")


class AuditPublisher(Protocol):
    async def publish(
        self, event_type: str, user_email: str, details: dict[str, Any] | None = None
    ) -> None: ...


class LoggingAuditPublisher:
    """Mesmo formato do AuditEvent do Spring: eventType, userEmail, occurredAt, details."""

    async def publish(
        self, event_type: str, user_email: str, details: dict[str, Any] | None = None
    ) -> None:
        log.info(
            "audit eventType=%s userEmail=%s occurredAt=%s details=%s",
            event_type,
            user_email,
            datetime.now(UTC).isoformat(),
            details or {},
        )


def get_audit_publisher() -> AuditPublisher:
    return LoggingAuditPublisher()
