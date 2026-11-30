"""Fábrica de clientes aiokafka e o ciclo de vida do Kafka na aplicação.

Segurança: SASL_SSL com mecanismo PLAIN **só** quando usuário e senha vêm preenchidos (broker
gerenciado em produção, como o worker Node faz); sem credenciais é PLAINTEXT, que é o que o
Redpanda do compose fala. Nada de credencial é logado.

`KafkaRuntime` é o que o `lifespan` do `main.py` sobe quando há `KAFKA_BOOTSTRAP_SERVERS`:
- o producer (compartilhado pelo pedido de geração e pela auditoria) conecta numa tarefa de
  fundo com backoff, então a API sobe mesmo com o broker fora do ar e passa a publicar quando
  ele voltar (até lá os publishers devolvem False / só logam);
- o consumer do tópico de resultado roda em outra tarefa (`ResultConsumer`), que nunca morre.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.helpers import create_ssl_context

from app.core.config import Settings

log = logging.getLogger(__name__)

BACKOFF_INITIAL_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 30.0


def client_options(settings: Settings) -> dict[str, Any]:
    """Opções comuns a producer e consumer (bootstrap + segurança)."""
    options: dict[str, Any] = {
        "bootstrap_servers": [s.strip() for s in settings.kafka_bootstrap_servers.split(",")],
    }
    if settings.kafka_sasl_username and settings.kafka_sasl_password:
        options.update(
            security_protocol="SASL_SSL",
            sasl_mechanism="PLAIN",
            sasl_plain_username=settings.kafka_sasl_username,
            sasl_plain_password=settings.kafka_sasl_password,
            ssl_context=create_ssl_context(),
        )
    else:
        options["security_protocol"] = "PLAINTEXT"
    return options


def create_producer(settings: Settings) -> AIOKafkaProducer:
    # acks="all": o pedido de geração só conta como publicado quando o broker confirmou.
    return AIOKafkaProducer(acks="all", **client_options(settings))


def create_result_consumer(settings: Settings) -> AIOKafkaConsumer:
    """Consumer do tópico de resultado, no grupo do Spring (as partições são divididas, D14).

    `earliest` como o `auto-offset-reset` do Spring: um grupo novo não perde resultados que o
    worker publicou antes de a API subir.
    """
    return AIOKafkaConsumer(
        settings.kafka_workout_gen_result_topic,
        group_id=settings.kafka_workout_gen_consumer_group,
        auto_offset_reset="earliest",
        enable_auto_commit=True,
        **client_options(settings),
    )


class ResultConsumer:
    """Loop do consumer do resultado. **Nunca morre em silêncio**.

    Qualquer exceção (broker fora, rebalance, erro do handler) é logada; o consumer é parado,
    recriado e reconectado com backoff exponencial (1 s até 30 s). Só o cancelamento (no
    encerramento da aplicação) termina o loop. O handler recebe o valor cru da mensagem; o
    `handle_result` já não lança, mas o loop se protege mesmo assim.
    """

    def __init__(
        self,
        consumer_factory: Callable[[], Any],
        handler: Callable[[bytes | None], Awaitable[None]],
        *,
        backoff_initial: float = BACKOFF_INITIAL_SECONDS,
        backoff_max: float = BACKOFF_MAX_SECONDS,
    ):
        self._factory = consumer_factory
        self._handler = handler
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self.restarts = 0  # quantas vezes reconectou (observabilidade e testes)

    async def run(self) -> None:
        backoff = self._backoff_initial
        while True:
            consumer = None
            try:
                consumer = self._factory()
                await consumer.start()
                log.info("Consumer de resultado de geração conectado")
                backoff = self._backoff_initial
                async for message in consumer:
                    await self._handle(message)
                # Iteração terminou sem erro (consumer parado por fora): reconecta.
                log.warning("Consumer de resultado de geração parou de entregar mensagens")
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception(
                    "Consumer de resultado de geração falhou; reconectando em %.1f s", backoff
                )
            finally:
                if consumer is not None:
                    await _stop_quietly(consumer, "consumer")
            self.restarts += 1
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self._backoff_max)

    async def _handle(self, message: Any) -> None:
        try:
            await self._handler(message.value)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Não deveria acontecer (handle_result não lança), mas uma mensagem não derruba o loop.
            log.exception(
                "Handler de resultado lançou exceção; mensagem descartada: offset=%s",
                getattr(message, "offset", None),
            )


async def _stop_quietly(client: Any, name: str) -> None:
    try:
        await client.stop()
    except Exception:
        log.warning("Falha ao parar o %s Kafka", name, exc_info=True)


class KafkaRuntime:
    """Producer + consumer da aplicação, criados no `lifespan` e encerrados com ela."""

    def __init__(
        self,
        *,
        producer_factory: Callable[[], Any],
        result_consumer: ResultConsumer,
        backoff_initial: float = BACKOFF_INITIAL_SECONDS,
        backoff_max: float = BACKOFF_MAX_SECONDS,
    ):
        self._producer_factory = producer_factory
        self._result_consumer = result_consumer
        self._backoff_initial = backoff_initial
        self._backoff_max = backoff_max
        self.producer: Any | None = None  # None até o broker responder
        self._tasks: list[asyncio.Task[None]] = []

    def get_producer(self) -> Any | None:
        return self.producer

    async def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._connect_producer(), name="kafka-producer-connect"),
            asyncio.create_task(self._result_consumer.run(), name="kafka-result-consumer"),
        ]

    async def wait_producer(self, timeout: float) -> bool:
        """Espera o producer conectar (usado no teste de integração)."""
        deadline = asyncio.get_running_loop().time() + timeout
        while self.producer is None:
            if asyncio.get_running_loop().time() >= deadline:
                return False
            await asyncio.sleep(0.05)
        return True

    async def _connect_producer(self) -> None:
        backoff = self._backoff_initial
        while True:
            producer = self._producer_factory()
            try:
                await producer.start()
            except asyncio.CancelledError:
                await _stop_quietly(producer, "producer")
                raise
            except Exception as e:
                log.warning(
                    "Producer Kafka não conectou (%s); nova tentativa em %.1f s",
                    type(e).__name__,
                    backoff,
                )
                await _stop_quietly(producer, "producer")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, self._backoff_max)
                continue
            self.producer = producer
            log.info("Producer Kafka conectado")
            return

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                log.warning("Tarefa Kafka terminou com erro no encerramento", exc_info=True)
        self._tasks = []
        if self.producer is not None:
            producer, self.producer = self.producer, None
            await _stop_quietly(producer, "producer")
        log.info("Kafka encerrado")
