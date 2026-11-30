import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.api.routes import auth, body, generation, health, workouts
from app.core.config import get_settings
from app.core.error_handlers import register_error_handlers
from app.core.rate_limit import RateLimitMiddleware
from app.messaging.audit import KafkaAuditPublisher, LoggingAuditPublisher
from app.messaging.generation import KafkaRequestPublisher, UnavailableRequestPublisher
from app.messaging.kafka import (
    KafkaRuntime,
    ResultConsumer,
    create_producer,
    create_result_consumer,
)
from app.services.generation import handle_result

log = logging.getLogger(__name__)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Sobe o Kafka só quando `KAFKA_BOOTSTRAP_SERVERS` está definido (D18).

    Sem Kafka: publisher de geração indisponível (202 com FAILED) e auditoria só em log; a app
    sobe e funciona normalmente. Com Kafka: producer compartilhado (conecta em segundo plano,
    então a app sobe mesmo com o broker fora) e o consumer do resultado como tarefa de fundo
    (D14). No encerramento, cancela as tarefas e para producer e consumer.
    """
    current = get_settings()
    app.state.request_publisher = UnavailableRequestPublisher()
    app.state.audit_publisher = LoggingAuditPublisher()
    app.state.kafka = None

    if not current.kafka_enabled:
        log.info("KAFKA_BOOTSTRAP_SERVERS vazio: Kafka desligado (geração vira FAILED, D18)")
        yield
        return

    runtime = KafkaRuntime(
        producer_factory=lambda: create_producer(current),
        result_consumer=ResultConsumer(lambda: create_result_consumer(current), handle_result),
    )
    await runtime.start()
    app.state.kafka = runtime
    app.state.request_publisher = KafkaRequestPublisher(
        runtime.get_producer, current.kafka_workout_gen_requested_topic
    )
    app.state.audit_publisher = KafkaAuditPublisher(runtime.get_producer, current.kafka_audit_topic)
    log.info("Kafka ligado: bootstrap=%s", current.kafka_bootstrap_servers)
    try:
        yield
    finally:
        await runtime.stop()
        app.state.request_publisher = UnavailableRequestPublisher()
        app.state.audit_publisher = LoggingAuditPublisher()
        app.state.kafka = None


app = FastAPI(
    title=settings.app_name,
    description="Backend do FitAI em FastAPI (migração incremental do Spring Boot).",
    version="0.1.0",
    lifespan=lifespan,
)

# Adicionado antes do CORS para ficar por dentro dele: o 429 também sai com headers CORS.
app.add_middleware(RateLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(workouts.router)
app.include_router(body.measurements_router)
app.include_router(body.photos_router)
app.include_router(body.goals_router)
app.include_router(generation.router)

register_error_handlers(app)


def _openapi_without_422() -> dict:
    """O FastAPI documenta um 422 automático em toda rota com corpo/parâmetros, mas o handler
    global converte a validação em **400** `{"error","fields"}` (contrato do Spring). Tira o
    422 do `/docs` para a documentação dizer o que a API realmente responde."""
    if app.openapi_schema is None:
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        for path in schema.get("paths", {}).values():
            for operation in path.values():
                if isinstance(operation, dict):
                    operation.get("responses", {}).pop("422", None)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = _openapi_without_422  # type: ignore[method-assign]
