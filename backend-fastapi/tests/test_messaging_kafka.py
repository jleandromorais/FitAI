"""Mensageria sem broker: publishers, loop do consumer, runtime e lifespan (D6 a D8).

Tudo com producers/consumers falsos; o teste com o Redpanda de verdade está em
`test_generation_kafka_integration.py` (marcado `integration`).
"""

import asyncio
import json
import logging
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.messaging.audit import KafkaAuditPublisher, LoggingAuditPublisher
from app.messaging.generation import KafkaRequestPublisher, UnavailableRequestPublisher
from app.messaging.kafka import KafkaRuntime, ResultConsumer, client_options
from app.schemas.generation import WorkoutGenerationRequestedEvent

EVENT = WorkoutGenerationRequestedEvent(
    job_id=42,
    user_email="ana@example.com",
    level="Iniciante",
    goal="Força",
    days="3 dias",
    equipment="Academia completa",
    duration="45 min",
    requested_at=datetime(2026, 11, 27, 12, 0, 0),
)


def settings(**overrides) -> Settings:
    base = {
        "database_url": "postgresql+asyncpg://u:p@localhost/db",
        "jwt_secret": "x" * 40,
        "kafka_bootstrap_servers": "localhost:9092",
    }
    return Settings(_env_file=None, **(base | overrides))


# --- Fábrica (segurança) ---


def test_client_options_plaintext_without_credentials():
    opts = client_options(settings(kafka_bootstrap_servers="a:9092, b:9092"))
    assert opts == {"bootstrap_servers": ["a:9092", "b:9092"], "security_protocol": "PLAINTEXT"}


def test_client_options_sasl_ssl_only_with_both_credentials():
    only_user = client_options(settings(kafka_sasl_username="u", kafka_sasl_password=""))
    assert only_user["security_protocol"] == "PLAINTEXT"

    opts = client_options(settings(kafka_sasl_username="u", kafka_sasl_password="p"))
    assert opts["security_protocol"] == "SASL_SSL"
    assert opts["sasl_mechanism"] == "PLAIN"
    assert opts["sasl_plain_username"] == "u"
    assert opts["ssl_context"] is not None


# --- KafkaRequestPublisher ---


class FakeProducer:
    def __init__(self, behavior: str = "ok"):
        self.behavior = behavior
        self.sent: list[tuple[str, bytes, bytes]] = []

    async def send_and_wait(self, topic, value=None, key=None):
        if self.behavior == "hang":
            await asyncio.sleep(60)
        if self.behavior == "error":
            raise RuntimeError("broker fora do ar")
        self.sent.append((topic, value, key))
        return SimpleNamespace(offset=0)

    async def send(self, topic, value=None, key=None):
        if self.behavior == "hang":
            await asyncio.sleep(60)
        if self.behavior == "error":
            raise RuntimeError("buffer cheio")
        self.sent.append((topic, value, key))
        fut = asyncio.get_running_loop().create_future()
        if self.behavior == "delivery-fails":
            fut.set_exception(RuntimeError("entrega falhou"))
        else:
            fut.set_result(SimpleNamespace(offset=0))
        return fut


async def test_request_publisher_success_key_is_job_id_text():
    producer = FakeProducer()
    pub = KafkaRequestPublisher(lambda: producer, "fitai.workout-generation-requested")
    assert await pub.publish(EVENT) is True
    topic, value, key = producer.sent[0]
    assert topic == "fitai.workout-generation-requested"
    assert key == b"42"
    body = json.loads(value)
    assert body["jobId"] == 42
    assert body["requestedAt"] == "2026-11-27T12:00:00Z"
    assert body["goal"] == "Força"


async def test_request_publisher_timeout_returns_false(caplog):
    pub = KafkaRequestPublisher(lambda: FakeProducer("hang"), "t", timeout=0.05)
    with caplog.at_level(logging.WARNING):
        assert await pub.publish(EVENT) is False
    assert "Timeout" in caplog.text


async def test_request_publisher_error_returns_false(caplog):
    pub = KafkaRequestPublisher(lambda: FakeProducer("error"), "t")
    with caplog.at_level(logging.WARNING):
        assert await pub.publish(EVENT) is False
    assert "broker fora do ar" in caplog.text


async def test_request_publisher_without_connected_producer_returns_false():
    pub = KafkaRequestPublisher(lambda: None, "t")
    assert await pub.publish(EVENT) is False


async def test_default_timeout_is_five_seconds():
    pub = KafkaRequestPublisher(lambda: None, "t")
    assert pub._timeout == 5.0


# --- KafkaAuditPublisher (melhor esforço) ---


async def test_audit_publisher_format_matches_spring_audit_event():
    producer = FakeProducer()
    pub = KafkaAuditPublisher(lambda: producer, "fitai.audit-events")
    await pub.publish("user.login", "ana@example.com", {"method": "password"})
    topic, value, key = producer.sent[0]
    assert topic == "fitai.audit-events"
    assert key == b"ana@example.com"
    body = json.loads(value)
    assert list(body) == ["eventType", "userEmail", "occurredAt", "details"]
    assert body["eventType"] == "user.login"
    assert body["details"] == {"method": "password"}
    assert body["occurredAt"].endswith("Z")
    datetime.fromisoformat(body["occurredAt"].removesuffix("Z"))


@pytest.mark.parametrize("behavior", ["error", "hang", "delivery-fails"])
async def test_audit_publisher_failure_only_warns(behavior, caplog):
    pub = KafkaAuditPublisher(lambda: FakeProducer(behavior), "t", enqueue_timeout=0.05)
    with caplog.at_level(logging.WARNING, logger="fitai.audit"):
        await pub.publish("user.registered", "ana@example.com", {})  # não lança
        await asyncio.sleep(0)  # deixa o callback de entrega rodar
    assert "Falha ao publicar evento de auditoria 'user.registered'" in caplog.text


async def test_audit_publisher_without_producer_only_warns(caplog):
    pub = KafkaAuditPublisher(lambda: None, "t")
    with caplog.at_level(logging.WARNING, logger="fitai.audit"):
        await pub.publish("user.login", "ana@example.com", {})
    assert "producer não conectado" in caplog.text


async def test_login_still_works_when_audit_kafka_fails(client, monkeypatch):
    """Ponta a ponta: um publisher Kafka quebrado não afeta cadastro nem login."""
    from app.main import app

    monkeypatch.setattr(
        app.state,
        "audit_publisher",
        KafkaAuditPublisher(lambda: FakeProducer("error"), "t"),
        raising=False,
    )
    creds = {"email": "ana@example.com", "password": "senha123"}
    r = await client.post("/auth/register", json={"name": "Ana", **creds})
    assert r.status_code == 200
    r = await client.post("/auth/login", json=creds)
    assert r.status_code == 200


# --- ResultConsumer (nunca morre) ---


class FakeConsumer:
    """Entrega as mensagens da lista e depois fica parado, como um consumer sem tráfego."""

    def __init__(self, values, *, fail_start=False, fail_after=False):
        self.values = list(values)
        self.fail_start = fail_start
        self.fail_after = fail_after
        self.stopped = False

    async def start(self):
        if self.fail_start:
            raise ConnectionError("broker fora do ar")

    async def stop(self):
        self.stopped = True

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for i, v in enumerate(self.values):
            yield SimpleNamespace(value=v, offset=i)
        if self.fail_after:
            raise RuntimeError("conexão perdida")
        await asyncio.Event().wait()


async def wait_until(predicate, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < deadline, "condição não atingida a tempo"
        await asyncio.sleep(0.01)


async def test_consumer_survives_handler_exception(caplog):
    handled = []

    async def handler(value):
        if value == b"ruim":
            raise ValueError("handler quebrou")
        handled.append(value)

    consumer = FakeConsumer([b"ruim", b"bom"])
    rc = ResultConsumer(lambda: consumer, handler, backoff_initial=0.01)
    with caplog.at_level(logging.ERROR):
        task = asyncio.create_task(rc.run())
        await wait_until(lambda: handled == [b"bom"])
    assert not task.done()
    assert rc.restarts == 0  # a mensagem ruim não derrubou nem reiniciou o consumer
    assert "Handler de resultado lançou exceção" in caplog.text
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert consumer.stopped


async def test_consumer_reconnects_after_start_failure_and_lost_connection(caplog):
    handled = []
    consumers = [
        FakeConsumer([], fail_start=True),
        FakeConsumer([b"1"], fail_after=True),
        FakeConsumer([b"2"]),
    ]
    created = []

    def factory():
        c = consumers[len(created)]
        created.append(c)
        return c

    async def handler(value):
        handled.append(value)

    rc = ResultConsumer(factory, handler, backoff_initial=0.01, backoff_max=0.02)
    with caplog.at_level(logging.ERROR):
        task = asyncio.create_task(rc.run())
        await wait_until(lambda: handled == [b"1", b"2"])
    assert rc.restarts == 2
    assert all(c.stopped for c in created[:2])  # sempre para o consumer antes de recriar
    assert not created[2].stopped  # o terceiro segue consumindo
    assert "reconectando" in caplog.text
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert created[2].stopped


async def test_consumer_with_real_handle_result_survives_garbage(caplog):
    """O handler real (`handle_result`) com lixo: loga e segue, sem tocar no banco."""
    from app.services.generation import handle_result

    consumer = FakeConsumer([b"{nao e json", None, b"[]"])
    rc = ResultConsumer(lambda: consumer, handle_result, backoff_initial=0.01)
    with caplog.at_level(logging.WARNING):
        task = asyncio.create_task(rc.run())
        await wait_until(lambda: caplog.text.count("descartad") >= 3)
    assert not task.done() and rc.restarts == 0
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


# --- KafkaRuntime ---


class FakeLifecycleProducer(FakeProducer):
    def __init__(self, fail_start=False):
        super().__init__()
        self.fail_start = fail_start
        self.started = False
        self.stopped = False

    async def start(self):
        if self.fail_start:
            raise ConnectionError("sem broker")
        self.started = True

    async def stop(self):
        self.stopped = True


async def test_runtime_connects_producer_with_retry_and_stops_cleanly():
    producers = [FakeLifecycleProducer(fail_start=True), FakeLifecycleProducer()]
    made = []

    def producer_factory():
        p = producers[len(made)]
        made.append(p)
        return p

    consumer = FakeConsumer([])
    rc = ResultConsumer(lambda: consumer, lambda v: asyncio.sleep(0), backoff_initial=0.01)
    runtime = KafkaRuntime(
        producer_factory=producer_factory, result_consumer=rc, backoff_initial=0.01
    )
    assert runtime.get_producer() is None
    await runtime.start()
    assert await runtime.wait_producer(2.0)
    assert runtime.get_producer() is producers[1]
    assert producers[0].stopped  # o que falhou foi descartado

    # Publisher ligado ao runtime publica de verdade depois que o producer conectou.
    pub = KafkaRequestPublisher(runtime.get_producer, "t")
    assert await pub.publish(EVENT) is True

    await runtime.stop()
    assert producers[1].stopped
    assert consumer.stopped
    assert runtime.get_producer() is None
    assert all(t.done() for t in asyncio.all_tasks() if t.get_name().startswith("kafka-"))


async def test_runtime_stop_while_broker_never_answers():
    rc = ResultConsumer(
        lambda: FakeConsumer([], fail_start=True), lambda v: asyncio.sleep(0), backoff_initial=0.01
    )
    runtime = KafkaRuntime(
        producer_factory=lambda: FakeLifecycleProducer(fail_start=True),
        result_consumer=rc,
        backoff_initial=0.01,
    )
    await runtime.start()
    await asyncio.sleep(0.05)
    await asyncio.wait_for(runtime.stop(), timeout=2.0)  # não trava no encerramento
    assert runtime.get_producer() is None


# --- lifespan ---


async def test_lifespan_without_kafka_keeps_unavailable_publishers():
    from app.main import app, lifespan

    async with lifespan(app):
        assert isinstance(app.state.request_publisher, UnavailableRequestPublisher)
        assert isinstance(app.state.audit_publisher, LoggingAuditPublisher)
        assert app.state.kafka is None
        assert not [t for t in asyncio.all_tasks() if t.get_name().startswith("kafka-")]


async def test_app_starts_and_serves_without_kafka(client, make_user):
    """Com o lifespan rodando e sem broker: health ok e POST de geração dá 202 FAILED (D18)."""
    from app.main import app

    async with app.router.lifespan_context(app):
        r = await client.get("/health")
        assert r.status_code == 200
        h = await make_user()
        r = await client.post(
            "/workout-generation-jobs",
            json={
                "level": "Iniciante",
                "goal": "Força",
                "days": "3 dias",
                "equipment": "Academia completa",
                "duration": "45 min",
            },
            headers=h,
        )
    assert r.status_code == 202
    assert r.json()["status"] == "FAILED"


async def test_lifespan_with_kafka_wires_kafka_publishers(monkeypatch):
    """Com bootstrap definido, o lifespan liga os publishers Kafka e desliga no fim."""
    import app.main as main

    fake_settings = settings(kafka_bootstrap_servers="broker:9092")
    producer = FakeLifecycleProducer()
    consumer = FakeConsumer([])
    monkeypatch.setattr(main, "get_settings", lambda: fake_settings)
    monkeypatch.setattr(main, "create_producer", lambda s: producer)
    monkeypatch.setattr(main, "create_result_consumer", lambda s: consumer)

    async with main.lifespan(main.app):
        assert isinstance(main.app.state.request_publisher, KafkaRequestPublisher)
        assert isinstance(main.app.state.audit_publisher, KafkaAuditPublisher)
        assert await main.app.state.kafka.wait_producer(2.0)
    assert producer.stopped and consumer.stopped
    assert isinstance(main.app.state.request_publisher, UnavailableRequestPublisher)
    assert isinstance(main.app.state.audit_publisher, LoggingAuditPublisher)
