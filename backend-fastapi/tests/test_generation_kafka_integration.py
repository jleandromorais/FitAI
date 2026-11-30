"""Ida e volta real com o Redpanda do docker-compose (marcado `integration`).

Só roda com `KAFKA_BOOTSTRAP_SERVERS` no ambiente do processo (o `.env` não conta). Contra o
compose da raiz, o endereço do host é `localhost:9092`: a porta 9092 do host vai para o
listener `external` (19092) do container, que se anuncia como `localhost:9092`.

    $env:KAFKA_BOOTSTRAP_SERVERS="localhost:9092"; .venv/Scripts/python -m pytest -m integration

O worker Node é **simulado** por um produtor de teste (não temos a chave da Groq). Tópicos e
grupo são exclusivos de cada execução, para não misturar com o Spring/worker reais.
"""

import asyncio
import json
import uuid

import pytest
from aiokafka import AIOKafkaConsumer, AIOKafkaProducer
from aiokafka.admin import AIOKafkaAdminClient, NewTopic

from app.core.config import get_settings

pytestmark = pytest.mark.integration

REQUEST_BODY = {
    "level": "Intermediário",
    "goal": "Hipertrofia",
    "days": "4 dias",
    "equipment": "Academia completa",
    "duration": "60 min",
}

WORKOUTS = [
    {
        "name": "Treino A - Peito",
        "code": "A",
        "schedule": "Seg, Qui",
        "tags": ["Hipertrofia"],
        "exercises": [
            {
                "id": None,
                "name": "Supino reto",
                "muscle": "Peitoral",
                "restSeconds": 90,
                "sets": [{"id": None, "reps": 10, "weight": 60.0, "done": False, "prev": 0.0}],
            }
        ],
    }
]


@pytest.fixture
async def kafka_env(kafka_bootstrap, monkeypatch):
    """Tópicos e grupo isolados, criados antes de a app subir, e settings recarregados."""
    run = uuid.uuid4().hex[:8]
    topics = {
        "requested": f"it-{run}.workout-generation-requested",
        "result": f"it-{run}.workout-generation-result",
        "audit": f"it-{run}.audit-events",
    }
    admin = AIOKafkaAdminClient(bootstrap_servers=kafka_bootstrap)
    await admin.start()
    try:
        await admin.create_topics(
            [NewTopic(name=t, num_partitions=1, replication_factor=1) for t in topics.values()]
        )
    finally:
        await admin.close()

    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", kafka_bootstrap)
    monkeypatch.setenv("KAFKA_WORKOUT_GEN_REQUESTED_TOPIC", topics["requested"])
    monkeypatch.setenv("KAFKA_WORKOUT_GEN_RESULT_TOPIC", topics["result"])
    monkeypatch.setenv("KAFKA_AUDIT_TOPIC", topics["audit"])
    monkeypatch.setenv("KAFKA_WORKOUT_GEN_CONSUMER_GROUP", f"it-{run}-backend-results")
    get_settings.cache_clear()
    yield {"bootstrap": kafka_bootstrap, **topics}
    get_settings.cache_clear()  # o monkeypatch restaura o ambiente; o próximo get_settings relê


async def read_one(bootstrap: str, topic: str, *, match=lambda m: True, timeout: float = 20.0):
    consumer = AIOKafkaConsumer(
        topic, bootstrap_servers=bootstrap, auto_offset_reset="earliest", group_id=None
    )
    await consumer.start()
    try:
        async with asyncio.timeout(timeout):
            async for message in consumer:
                if match(message):
                    return message
    finally:
        await consumer.stop()


async def test_round_trip_post_publishes_worker_result_turns_job_done(client, make_user, kafka_env):
    from app.main import app

    async with app.router.lifespan_context(app):
        assert app.state.kafka is not None
        assert await app.state.kafka.wait_producer(15.0), "producer não conectou ao Redpanda"

        h = await make_user("ana@example.com")
        r = await client.post("/workout-generation-jobs", json=REQUEST_BODY, headers=h)
        assert r.status_code == 202, r.text
        job = r.json()
        assert job["status"] == "PENDING"
        job_id = job["id"]

        # 1) O pedido chegou ao tópico com chave = jobId e o JSON que o worker lê.
        request_msg = await read_one(kafka_env["bootstrap"], kafka_env["requested"])
        assert request_msg.key == str(job_id).encode()
        event = json.loads(request_msg.value)
        assert set(event) == {
            "jobId",
            "userEmail",
            "level",
            "goal",
            "days",
            "equipment",
            "duration",
            "requestedAt",
        }
        assert event["jobId"] == job_id
        assert event["userEmail"] == "ana@example.com"
        assert {k: event[k] for k in REQUEST_BODY} == REQUEST_BODY

        # 2) Worker simulado: publica o resultado DONE no tópico de resultado.
        producer = AIOKafkaProducer(bootstrap_servers=kafka_env["bootstrap"])
        await producer.start()
        try:
            result = {
                "jobId": job_id,
                "userEmail": "ana@example.com",
                "status": "DONE",
                "workouts": WORKOUTS,
                "errorMessage": None,
                "completedAt": "2026-11-27T12:00:05.123Z",
            }
            await producer.send_and_wait(
                kafka_env["result"], json.dumps(result).encode(), key=str(job_id).encode()
            )
        finally:
            await producer.stop()

        # 3) O consumer da app aplica o resultado; o polling passa a mostrar DONE.
        body = None
        async with asyncio.timeout(30):
            while True:
                r = await client.get(f"/workout-generation-jobs/{job_id}", headers=h)
                assert r.status_code == 200
                body = r.json()
                if body["status"] != "PENDING":
                    break
                await asyncio.sleep(0.25)
        assert body == {"id": job_id, "status": "DONE", "workouts": WORKOUTS, "errorMessage": None}

        # 4) A auditoria do cadastro foi publicada de verdade, no formato do Spring.
        audit_msg = await read_one(
            kafka_env["bootstrap"],
            kafka_env["audit"],
            match=lambda m: json.loads(m.value)["eventType"] == "user.registered",
        )
        audit = json.loads(audit_msg.value)
        assert audit_msg.key == b"ana@example.com"
        assert list(audit) == ["eventType", "userEmail", "occurredAt", "details"]
        assert audit["userEmail"] == "ana@example.com"

    # Encerramento limpo: nada de tarefa Kafka viva depois do lifespan.
    assert app.state.kafka is None
    assert not [
        t for t in asyncio.all_tasks() if t.get_name().startswith("kafka-") and not t.done()
    ]
