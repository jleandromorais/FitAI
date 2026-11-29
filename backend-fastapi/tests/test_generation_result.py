"""`handle_result`: o consumer do resultado do worker, testado sem Kafka (Postgres real)."""

import json
import logging
from datetime import datetime

import pytest

from app.services.generation import handle_result
from tests.test_generation_api import WORKOUTS, insert_job, load_job

FIXED = datetime(2026, 11, 27, 15, 0, 0)


def clock() -> datetime:
    return FIXED


def payload(job_id, **overrides) -> str:
    """Formato que o worker produz (consumer.js)."""
    data = {
        "jobId": job_id,
        "userEmail": "ana@example.com",
        "status": "DONE",
        "workouts": WORKOUTS,
        "errorMessage": None,
        "completedAt": "2026-11-27T15:00:00.000Z",
    }
    data.update(overrides)
    return json.dumps(data)


@pytest.fixture
async def job_id(make_user):
    await make_user()
    return await insert_job("ana@example.com", error_message="erro antigo")


async def test_done_saves_workouts_and_clears_error(job_id):
    await handle_result(payload(job_id).encode(), clock=clock)
    job = await load_job(job_id)
    assert job.status == "DONE"
    assert json.loads(job.result_json) == WORKOUTS
    assert job.error_message is None
    assert job.updated_at == FIXED


async def test_done_then_get_returns_workouts(client, make_user):
    h = await make_user()
    jid = await insert_job("ana@example.com")
    await handle_result(payload(jid), clock=clock)
    body = (await client.get(f"/workout-generation-jobs/{jid}", headers=h)).json()
    assert body == {"id": jid, "status": "DONE", "workouts": WORKOUTS, "errorMessage": None}


async def test_done_with_null_workouts_stores_null(job_id):
    await handle_result(payload(job_id, workouts=None), clock=clock)
    job = await load_job(job_id)
    assert job.status == "DONE"
    assert job.result_json == "null"  # writeValueAsString(null) do Spring


async def test_failed_saves_error_and_clears_workouts(job_id):
    await handle_result(payload(job_id), clock=clock)  # primeiro DONE
    await handle_result(
        payload(
            job_id,
            status="FAILED",
            workouts=None,
            errorMessage="Cota diária da IA excedida, tente novamente mais tarde.",
        ),
        clock=clock,
    )
    job = await load_job(job_id)
    assert job.status == "FAILED"
    assert job.error_message == "Cota diária da IA excedida, tente novamente mais tarde."
    assert job.result_json is None


async def test_processing_only_changes_status(job_id):
    await handle_result(payload(job_id, status="PROCESSING"), clock=clock)
    job = await load_job(job_id)
    assert job.status == "PROCESSING"
    assert job.error_message == "erro antigo"  # intocado, como no Spring
    assert job.result_json is None


async def test_duplicate_delivery_is_idempotent(job_id):
    for _ in range(2):
        await handle_result(payload(job_id), clock=clock)
    job = await load_job(job_id)
    assert job.status == "DONE"
    assert json.loads(job.result_json) == WORKOUTS


async def test_missing_job_is_ignored(make_user, caplog):
    await make_user()
    with caplog.at_level(logging.WARNING):
        await handle_result(payload(424242), clock=clock)
    assert "job inexistente" in caplog.text


@pytest.mark.parametrize("status", ["DESCONHECIDO", "done", None])
async def test_unknown_status_is_ignored(job_id, caplog, status):
    with caplog.at_level(logging.WARNING):
        await handle_result(payload(job_id, status=status), clock=clock)
    job = await load_job(job_id)
    assert job.status == "PENDING"
    assert job.result_json is None
    assert "Status desconhecido" in caplog.text


@pytest.mark.parametrize("email", ["bia@example.com", None, "ANA@example.com"])
async def test_other_user_email_is_discarded_d17(job_id, caplog, email):
    with caplog.at_level(logging.WARNING):
        await handle_result(payload(job_id, userEmail=email), clock=clock)
    job = await load_job(job_id)
    assert job.status == "PENDING"  # D17: não grava nada
    assert job.result_json is None
    assert "não bate com o dono" in caplog.text


@pytest.mark.parametrize(
    "raw",
    [
        b"{nao e json",
        b"",
        b"[]",
        b'"texto"',
        b"\xff\xfe",
        '{"jobId": "abc"}',
        '{"jobId": 1, "workouts": "não é lista"}',
        '{"jobId": 1, "completedAt": "ontem"}',
        None,
    ],
)
async def test_malformed_payload_is_discarded(job_id, caplog, raw):
    with caplog.at_level(logging.WARNING):
        await handle_result(raw, clock=clock)
    job = await load_job(job_id)
    assert job.status == "PENDING"
    assert caplog.records  # sempre loga


async def test_missing_job_id_is_ignored(job_id):
    await handle_result(json.dumps({"status": "DONE", "userEmail": "ana@example.com"}))
    assert (await load_job(job_id)).status == "PENDING"


async def test_job_id_beyond_int64_does_not_raise(make_user, caplog):
    await make_user()
    with caplog.at_level(logging.WARNING):
        await handle_result(payload(2**70), clock=clock)
    assert caplog.records


async def test_unexpected_error_never_propagates(job_id, caplog):
    def broken_factory():
        raise RuntimeError("banco fora do ar")

    with caplog.at_level(logging.WARNING):
        await handle_result(payload(job_id), session_factory=broken_factory, clock=clock)
    assert "Erro inesperado" in caplog.text
    assert (await load_job(job_id)).status == "PENDING"
