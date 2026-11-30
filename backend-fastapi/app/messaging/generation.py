"""Publicação do pedido de geração de treino (tópico `fitai.workout-generation-requested`).

`RequestPublisher` é a interface que o serviço usa; devolve `True`/`False` em vez de lançar,
como o `WorkoutGenerationEventPublisher` do Spring, para o `enqueue` marcar o job FAILED na
hora. Com Kafka, vale a `KafkaRequestPublisher` (timeout de 5 s, chave = `jobId` em texto);
sem `KAFKA_BOOTSTRAP_SERVERS`, a `UnavailableRequestPublisher` (D18).
"""

import asyncio
import logging
from collections.abc import Callable
from typing import Any, Protocol

from fastapi import Request

from app.schemas.generation import WorkoutGenerationRequestedEvent

log = logging.getLogger(__name__)

PUBLISH_TIMEOUT_SECONDS = 5.0


class RequestPublisher(Protocol):
    async def publish(self, event: WorkoutGenerationRequestedEvent) -> bool:
        """True se o broker confirmou a mensagem; False em qualquer falha (nunca lança)."""
        ...


class UnavailableRequestPublisher:
    """Sem Kafka configurado: toda publicação falha, e o job vira FAILED com 202 (D18)."""

    async def publish(self, event: WorkoutGenerationRequestedEvent) -> bool:
        log.warning(
            "Kafka não configurado; pedido de geração não publicado: jobId=%s", event.job_id
        )
        return False


class KafkaRequestPublisher:
    """Publica e espera a confirmação do broker por até 5 s (`send(...).get(5, SECONDS)`).

    `get_producer` devolve o producer conectado ou `None` enquanto o broker não respondeu
    (o `KafkaRuntime` conecta em segundo plano); nesse caso a publicação falha na hora.
    """

    def __init__(
        self,
        get_producer: Callable[[], Any | None],
        topic: str,
        *,
        timeout: float = PUBLISH_TIMEOUT_SECONDS,
    ):
        self._get_producer = get_producer
        self._topic = topic
        self._timeout = timeout

    async def publish(self, event: WorkoutGenerationRequestedEvent) -> bool:
        producer = self._get_producer()
        if producer is None:
            log.warning(
                "Producer Kafka ainda não conectado; pedido não publicado: jobId=%s",
                event.job_id,
            )
            return False
        try:
            await asyncio.wait_for(
                producer.send_and_wait(
                    self._topic,
                    value=event.to_json().encode("utf-8"),
                    key=str(event.job_id).encode("utf-8"),
                ),
                timeout=self._timeout,
            )
            return True
        except TimeoutError:
            log.warning("Timeout ao publicar pedido de geração de treino: jobId=%s", event.job_id)
            return False
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning(
                "Falha ao publicar pedido de geração de treino: jobId=%s, erro=%s",
                event.job_id,
                e,
            )
            return False


_unavailable = UnavailableRequestPublisher()


def get_request_publisher(request: Request) -> RequestPublisher:
    """Dependência FastAPI: o publisher que o `lifespan` guardou no estado da app.

    Sem lifespan (testes com ASGITransport) ou sem Kafka, é o indisponível. Os testes também
    podem substituí-la por um publisher falso via `dependency_overrides`.
    """
    return getattr(request.app.state, "request_publisher", _unavailable)
