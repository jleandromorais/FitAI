"""Rotas /workout-generation-jobs no Postgres real, com publisher falso (sem Kafka)."""

import json
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.job import WorkoutGenerationJob
from app.models.user import User

WORKOUTS = [
    {
        "name": "Treino A",
        "code": "A",
        "schedule": "Seg, Qui",
        "tags": ["Hipertrofia"],
        "exercises": [
            {
                "id": None,
                "name": "Supino",
                "muscle": "Peitoral",
                "restSeconds": 90,
                "sets": [{"id": None, "reps": 10, "weight": 60.0, "done": False, "prev": 0.0}],
            }
        ],
    }
]


async def user_id(email: str) -> int:
    async with SessionLocal() as db:
        return (await db.execute(select(User.id).where(User.email == email))).scalar_one()


async def insert_job(
    email: str,
    *,
    status: str = "PENDING",
    result_json: str | None = None,
    error_message: str | None = None,
    created_at: datetime | None = None,
) -> int:
    uid = await user_id(email)
    now = created_at or datetime(2026, 11, 27, 12, 0)
    async with SessionLocal() as db:
        job = WorkoutGenerationJob(
            user_id=uid,
            status=status,
            request_params="{}",
            result_json=result_json,
            error_message=error_message,
            created_at=now,
            updated_at=now,
        )
        db.add(job)
        await db.commit()
        return job.id


async def load_job(job_id: int) -> WorkoutGenerationJob:
    async with SessionLocal() as db:
        return await db.get(WorkoutGenerationJob, job_id)


# --- GET /{id} (C3) ---


async def test_get_pending_job(client, make_user):
    h = await make_user()
    job_id = await insert_job("ana@example.com")
    r = await client.get(f"/workout-generation-jobs/{job_id}", headers=h)
    assert r.status_code == 200
    assert r.json() == {"id": job_id, "status": "PENDING", "workouts": None, "errorMessage": None}


async def test_get_done_job_returns_workouts(client, make_user):
    h = await make_user()
    job_id = await insert_job(
        "ana@example.com", status="DONE", result_json=json.dumps(WORKOUTS), error_message="velho"
    )
    body = (await client.get(f"/workout-generation-jobs/{job_id}", headers=h)).json()
    assert body["status"] == "DONE"
    assert body["workouts"] == WORKOUTS
    assert body["errorMessage"] is None  # só sai em FAILED


async def test_get_failed_job_returns_error_message(client, make_user):
    h = await make_user()
    job_id = await insert_job(
        "ana@example.com", status="FAILED", result_json=json.dumps(WORKOUTS), error_message="Ops."
    )
    body = (await client.get(f"/workout-generation-jobs/{job_id}", headers=h)).json()
    assert body == {"id": job_id, "status": "FAILED", "workouts": None, "errorMessage": "Ops."}


@pytest.mark.parametrize("corrupted", ["{nao e json", "null", "", '{"name": "não é lista"}'])
async def test_get_done_with_corrupted_result_json_returns_null_workouts(
    client, make_user, corrupted
):
    h = await make_user()
    job_id = await insert_job("ana@example.com", status="DONE", result_json=corrupted)
    r = await client.get(f"/workout-generation-jobs/{job_id}", headers=h)
    assert r.status_code == 200
    assert r.json()["workouts"] is None


async def test_get_job_of_other_user_is_404(client, make_user):
    await make_user("ana@example.com")
    h_bia = await make_user("bia@example.com", "Bia")
    job_id = await insert_job("ana@example.com")
    r = await client.get(f"/workout-generation-jobs/{job_id}", headers=h_bia)
    assert r.status_code == 404
    assert r.json() == {"error": "Job de geração de treino não encontrado."}


async def test_get_missing_job_is_404(client, make_user):
    h = await make_user()
    r = await client.get("/workout-generation-jobs/999999", headers=h)
    assert r.status_code == 404
    assert r.json() == {"error": "Job de geração de treino não encontrado."}


@pytest.mark.parametrize("bad_id", ["abc", "99999999999999999999"])
async def test_get_invalid_id_is_400(client, make_user, bad_id):
    h = await make_user()
    r = await client.get(f"/workout-generation-jobs/{bad_id}", headers=h)
    assert r.status_code == 400


async def test_get_requires_auth(client):
    r = await client.get("/workout-generation-jobs/1")
    assert r.status_code == 401


# --- POST (C4): enqueue com publisher falso ---

REQUEST = {
    "level": "Intermediário",
    "goal": "Hipertrofia",
    "days": "4 dias",
    "equipment": "Academia completa",
    "duration": "60 min",
}
NOW = datetime(2026, 11, 27, 12, 0, 0)


class FakePublisher:
    """Guarda os eventos; `result` controla o retorno, `boom` faz lançar exceção."""

    def __init__(self, result: bool = True, boom: bool = False):
        self.result = result
        self.boom = boom
        self.events = []
        self.job_seen_committed = None

    async def publish(self, event) -> bool:
        self.events.append(event)
        # D16: numa sessão independente, o job já tem que estar commitado como PENDING.
        job = await load_job(event.job_id)
        self.job_seen_committed = job.status if job else None
        if self.boom:
            raise RuntimeError("broker caiu")
        return self.result


@pytest.fixture
def use_publisher():
    from app.api.deps import get_clock
    from app.main import app
    from app.messaging.generation import get_request_publisher

    def _use(publisher: FakePublisher | None) -> None:
        if publisher is not None:
            app.dependency_overrides[get_request_publisher] = lambda: publisher
        app.dependency_overrides[get_clock] = lambda: lambda: NOW

    yield _use
    app.dependency_overrides.pop(get_request_publisher, None)
    app.dependency_overrides.pop(get_clock, None)


async def test_post_creates_pending_job_and_publishes(client, make_user, use_publisher):
    pub = FakePublisher()
    use_publisher(pub)
    h = await make_user()
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)

    assert r.status_code == 202
    body = r.json()
    assert body == {"id": body["id"], "status": "PENDING", "workouts": None, "errorMessage": None}

    job = await load_job(body["id"])
    assert job.status == "PENDING"
    assert job.user_id == await user_id("ana@example.com")
    assert job.created_at == NOW and job.updated_at == NOW
    # Mesmo JSON que o ObjectMapper do Spring grava (compacto, acentos em UTF-8, ordem do DTO).
    assert job.request_params == (
        '{"level":"Intermediário","goal":"Hipertrofia","days":"4 dias",'
        '"equipment":"Academia completa","duration":"60 min"}'
    )

    [event] = pub.events
    assert event.job_id == body["id"]
    assert event.user_email == "ana@example.com"
    assert (event.level, event.goal, event.days, event.equipment, event.duration) == tuple(
        REQUEST.values()
    )
    assert event.requested_at == NOW


async def test_post_commits_before_publishing(client, make_user, use_publisher):
    pub = FakePublisher()
    use_publisher(pub)
    h = await make_user()
    await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert pub.job_seen_committed == "PENDING"  # D16


@pytest.mark.parametrize("publisher", [FakePublisher(result=False), FakePublisher(boom=True)])
async def test_post_publish_failure_marks_failed_and_still_202(
    client, make_user, use_publisher, publisher
):
    use_publisher(publisher)
    h = await make_user()
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)

    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "FAILED"
    assert body["errorMessage"] == "Não foi possível iniciar a geração de treino. Tente novamente."
    assert body["workouts"] is None
    job = await load_job(body["id"])
    assert job.status == "FAILED"
    assert job.error_message == body["errorMessage"]
    assert publisher.job_seen_committed == "PENDING"  # o FAILED veio numa 2ª transação

    # O GET devolve o mesmo estado.
    r2 = await client.get(f"/workout-generation-jobs/{body['id']}", headers=h)
    assert r2.json() == body


async def test_post_without_kafka_is_202_failed(client, make_user):
    # Sem override: o publisher padrão é o "indisponível" (D18).
    h = await make_user()
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert r.status_code == 202
    assert r.json()["status"] == "FAILED"
    assert r.json()["errorMessage"] == (
        "Não foi possível iniciar a geração de treino. Tente novamente."
    )


async def test_quota_ten_pass_eleventh_is_429(client, make_user, use_publisher):
    use_publisher(FakePublisher())
    h = await make_user()
    for _ in range(10):
        r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
        assert r.status_code == 202
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert r.status_code == 429
    assert r.headers["retry-after"] == "3600"
    assert r.json() == {
        "error": "Limite de gerações de treino atingido. Tente novamente mais tarde."
    }


async def test_quota_counts_failed_jobs_and_does_not_create_job(client, make_user, use_publisher):
    use_publisher(FakePublisher(result=False))
    h = await make_user()
    for _ in range(10):
        assert (await client.post("/workout-generation-jobs", json=REQUEST, headers=h)).json()[
            "status"
        ] == "FAILED"
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert r.status_code == 429
    async with SessionLocal() as db:
        total = len((await db.execute(select(WorkoutGenerationJob.id))).all())
    assert total == 10


async def test_quota_window_is_one_hour_strictly_after(client, make_user, use_publisher):
    use_publisher(FakePublisher())
    h = await make_user()
    # 9 jobs dentro da janela e vários exatamente no limite ou antes (não contam).
    for _ in range(9):
        await insert_job("ana@example.com", created_at=NOW - timedelta(minutes=59))
    for _ in range(5):
        await insert_job("ana@example.com", created_at=NOW - timedelta(hours=1))
        await insert_job("ana@example.com", created_at=NOW - timedelta(hours=3))
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert r.status_code == 202  # 10º dentro da janela
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h)
    assert r.status_code == 429


async def test_quota_is_per_user(client, make_user, use_publisher):
    use_publisher(FakePublisher())
    await make_user("ana@example.com")
    h_bia = await make_user("bia@example.com", "Bia")
    for _ in range(10):
        await insert_job("ana@example.com", created_at=NOW - timedelta(minutes=1))
    r = await client.post("/workout-generation-jobs", json=REQUEST, headers=h_bia)
    assert r.status_code == 202


async def test_post_job_visible_only_to_owner(client, make_user, use_publisher):
    use_publisher(FakePublisher())
    h_ana = await make_user("ana@example.com")
    h_bia = await make_user("bia@example.com", "Bia")
    job_id = (await client.post("/workout-generation-jobs", json=REQUEST, headers=h_ana)).json()[
        "id"
    ]
    assert (
        await client.get(f"/workout-generation-jobs/{job_id}", headers=h_ana)
    ).status_code == 200
    assert (
        await client.get(f"/workout-generation-jobs/{job_id}", headers=h_bia)
    ).status_code == 404


async def test_post_validation_400_with_fields(client, make_user, use_publisher):
    pub = FakePublisher()
    use_publisher(pub)
    h = await make_user()
    r = await client.post(
        "/workout-generation-jobs",
        json={**REQUEST, "days": "4 dias extras", "level": "Expert", "goal": ""},
        headers=h,
    )
    assert r.status_code == 400
    assert r.json() == {
        "error": "Dados inválidos.",
        "fields": {
            "level": "Nível inválido.",
            "goal": "não pode estar em branco",
            "days": "Dias inválidos.",
        },
    }
    assert pub.events == []


async def test_post_malformed_json_is_400(client, make_user):
    h = await make_user()
    r = await client.post(
        "/workout-generation-jobs",
        content=b"{nao e json",
        headers={**h, "Content-Type": "application/json"},
    )
    assert r.status_code == 400
    assert r.json() == {"error": "Corpo da requisição inválido."}


async def test_post_requires_auth(client):
    r = await client.post("/workout-generation-jobs", json=REQUEST)
    assert r.status_code == 401
