"""Auditoria de eventos (`user.registered`, `user.login`, `workout.*`).

Sem Kafka, `LoggingAuditPublisher` só loga (D3). Com Kafka, `KafkaAuditPublisher` publica no
tópico `fitai.audit-events` com chave = `userEmail` e valor no formato do `AuditEvent` do
Spring: `{eventType, userEmail, occurredAt, details}`. É **melhor esforço**, como o
`AuditEventPublisher` do Spring: nenhuma falha de publicação quebra login, cadastro ou treino;
a falha só vira `warning`.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from fastapi import Request

from app.schemas.generation import dumps_compact

log = logging.getLogger("fitai.audit")

# Tempo máximo para entregar a mensagem ao buffer do producer. A confirmação do broker não é
# esperada (fire-and-forget, como o `kafkaTemplate.send(...).whenComplete` do Spring).
ENQUEUE_TIMEOUT_SECONDS = 2.0


class AuditPublisher(Protocol):
    async def publish(
        self, event_type: str, user_email: str, details: dict[str, Any] | None = None
    ) -> None: ...


def _now_iso() -> str:
    """`Instant.now()` serializado pelo Jackson: ISO-8601 em UTC com `Z`."""
    return datetime.now(UTC).replace(tzinfo=None).isoformat() + "Z"


def audit_event(
    event_type: str, user_email: str, details: dict[str, Any] | None, occurred_at: str
) -> dict[str, Any]:
    return {
        "eventType": event_type,
        "userEmail": user_email,
        "occurredAt": occurred_at,
        "details": details,
    }


class LoggingAuditPublisher:
    """Mesmo formato do AuditEvent do Spring: eventType, userEmail, occurredAt, details."""

    async def publish(
        self, event_type: str, user_email: str, details: dict[str, Any] | None = None
    ) -> None:
        log.info(
            "audit eventType=%s userEmail=%s occurredAt=%s details=%s",
            event_type,
            user_email,
            _now_iso(),
            details or {},
        )


class KafkaAuditPublisher:
    """Publica no tópico de auditoria; **nunca lança**."""

    def __init__(
        self,
        get_producer: Callable[[], Any | None],
        topic: str,
        *,
        enqueue_timeout: float = ENQUEUE_TIMEOUT_SECONDS,
    ):
        self._get_producer = get_producer
        self._topic = topic
        self._enqueue_timeout = enqueue_timeout

    async def publish(
        self, event_type: str, user_email: str, details: dict[str, Any] | None = None
    ) -> None:
        try:
            producer = self._get_producer()
            if producer is None:
                log.warning(
                    "Falha ao publicar evento de auditoria '%s': producer não conectado",
                    event_type,
                )
                return
            value = dumps_compact(audit_event(event_type, user_email, details, _now_iso()))
            future = await asyncio.wait_for(
                producer.send(
                    self._topic,
                    value=value.encode("utf-8"),
                    key=user_email.encode("utf-8") if user_email is not None else None,
                ),
                timeout=self._enqueue_timeout,
            )
            future.add_done_callback(lambda f: _log_delivery_failure(f, event_type))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("Falha ao publicar evento de auditoria '%s': %s", event_type, e)


def _log_delivery_failure(future: "asyncio.Future[Any]", event_type: str) -> None:
    if future.cancelled():
        log.warning("Falha ao publicar evento de auditoria '%s': cancelado", event_type)
    elif future.exception() is not None:
        log.warning(
            "Falha ao publicar evento de auditoria '%s': %s", event_type, future.exception()
        )


_logging_publisher = LoggingAuditPublisher()


def get_audit_publisher(request: Request) -> AuditPublisher:
    """Dependência FastAPI: o publisher do `lifespan` (Kafka) ou o que só loga."""
    return getattr(request.app.state, "audit_publisher", _logging_publisher)
