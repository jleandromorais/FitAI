"""Teste de contrato (/auth, /workouts, corpo, geração por IA): mesmos cenários nos dois backends.

Manda os mesmos cenários ao Spring e ao FastAPI e compara.

Não roda na CI (exige os dois backends no ar, cada um com seu banco). Uso:

    python scripts/contract_test.py --spring http://localhost:8080 --fastapi http://localhost:8000

Compara status HTTP e corpo normalizado (tokens viram "<token>", `fields` vira o conjunto de
nomes de campos). Cada backend recebe um e-mail único por execução, então pode rodar repetido.
O rate limit (10 req/60 s por IP) é respeitado esperando a janela virar; por isso leva alguns
minutos. `--rate-limit` adiciona o cenário que de fato estoura o limite (11ª requisição).

Divergências conhecidas e intencionais (decisões D1, D6 e D10 do plano.md): o FastAPI responde
401 (Spring tende a 403) em rota protegida sem token (cenário "workouts sem token"), recusa senha
com mais de 72 bytes (400, não coberto aqui) e inclui `fields` no 400 de `days` fora de 1-3650.
Esses cenários podem aparecer como DIFF e são esperados. Google só é testado com token inválido.

Passo 4 (progress, medidas, fotos e metas): as datas são relativas a hoje, então os dois backends
devem rodar no mesmo dia. O Spring usa a hora/fuso do servidor e o FastAPI usa UTC (D11): perto da
meia-noite o `currentStreak` pode divergir. `createdAt` da meta é mascarado.

Passo 5 (geração por IA): um único POST válido por backend (cada um vira uma chamada à Groq se o
worker real estiver no ar). O status do job depende do Kafka/worker de cada lado, então esses
dois cenários comparam só o formato (chaves e status válido). Validação, 404 e 400 de id são
comparados por inteiro; "geração sem token" é DIFF esperado (401 x 403).
"""

import argparse
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta

import httpx

LIMIT = 9  # margem abaixo de 10 req/60 s
WINDOW = 61


@dataclass
class Backend:
    name: str
    base_url: str
    client: httpx.Client = field(init=False)
    sent: list[float] = field(default_factory=list)

    def __post_init__(self):
        self.client = httpx.Client(base_url=self.base_url, timeout=30)

    def post(self, path: str, *, json=None, content=None, token: str | None = None):
        self._throttle()
        headers = {"Content-Type": "application/json"} if content is not None else {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return self.client.post(path, json=json, content=content, headers=headers)

    def call(self, method: str, path: str, *, json=None, token: str | None = None):
        """Rotas fora de /auth (sem rate limit); `token` é o access token."""
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.request(method, path, json=json, headers=headers)

    def _throttle(self):
        now = time.monotonic()
        self.sent = [t for t in self.sent if now - t < WINDOW]
        if len(self.sent) >= LIMIT:
            wait = WINDOW - (now - self.sent[0])
            print(f"  ... {self.name}: aguardando {wait:.0f}s pela janela do rate limit")
            time.sleep(max(wait, 0) + 1)
            self.sent = []
        self.sent.append(time.monotonic())


def normalize(resp: httpx.Response) -> tuple[int, object]:
    try:
        body = resp.json()
    except ValueError:
        return resp.status_code, f"<não-JSON: {resp.text[:60]!r}>"
    if isinstance(body, dict):
        body = dict(body)
        for key in ("token", "refreshToken"):
            if key in body:
                body[key] = "<token>"
        if isinstance(body.get("fields"), dict):
            body["fields"] = sorted(body["fields"])
    return resp.status_code, _mask(body)


# Ids dependem do banco de cada backend; datas dependem do relógio. Os dois viram marcadores.
_ID_KEYS = {"id", "workoutId", "exerciseId"}
_DATE_KEYS = {"executedAt", "createdAt"}


def _mask(value):
    if isinstance(value, list):
        return [_mask(v) for v in value]
    if isinstance(value, dict):
        return {
            k: (
                "<id>"
                if k in _ID_KEYS and v is not None
                else "<date>"
                if k in _DATE_KEYS
                else _mask(v)
            )
            for k, v in value.items()
        }
    return value


def run_scenarios(b: Backend, run_id: str, with_rate_limit: bool) -> dict[str, tuple]:
    email = f"contract-{run_id}@example.com"
    pw = "senha-contrato-1"
    out: dict[str, tuple] = {}

    def record(name: str, resp: httpx.Response, extra: dict | None = None):
        status, body = normalize(resp)
        out[name] = (status, body, extra or {})

    r = b.post("/auth/register", json={"name": "Contrato", "email": email, "password": pw})
    record("register ok", r)
    first_refresh = r.json().get("refreshToken", "") if r.status_code == 200 else ""

    record(
        "register duplicado",
        b.post("/auth/register", json={"name": "Contrato", "email": email, "password": pw}),
    )
    record(
        "register campos inválidos",
        b.post("/auth/register", json={"name": "", "email": "nao-e-email", "password": "123"}),
    )
    record("register JSON malformado", b.post("/auth/register", content="{nao e json"))
    r = b.post("/auth/login", json={"email": email, "password": pw})
    record("login ok", r)
    access_token = r.json().get("token", "") if r.status_code == 200 else ""
    record(
        "login senha errada", b.post("/auth/login", json={"email": email, "password": "errada!!"})
    )
    record(
        "login email inexistente",
        b.post("/auth/login", json={"email": f"nao-{run_id}@example.com", "password": pw}),
    )
    record("login sem campos", b.post("/auth/login", json={}))

    r = b.post("/auth/refresh", json={"refreshToken": first_refresh})
    # O login acima já trocou o refresh do usuário: o do register não vale mais (1 por usuário).
    record("refresh antigo (substituído pelo login)", r)
    r = b.post("/auth/login", json={"email": email, "password": pw})
    current = r.json().get("refreshToken", "") if r.status_code == 200 else ""
    r2 = b.post("/auth/refresh", json={"refreshToken": current})
    record("refresh ok", r2)
    record("refresh reaproveitado", b.post("/auth/refresh", json={"refreshToken": current}))
    record("refresh desconhecido", b.post("/auth/refresh", json={"refreshToken": "x" * 64}))

    record(
        "forgot-password email inexistente",
        b.post("/auth/forgot-password", json={"email": f"nao-{run_id}@example.com"}),
    )
    record("forgot-password email inválido", b.post("/auth/forgot-password", json={"email": "x"}))
    record(
        "reset-password token inválido",
        b.post("/auth/reset-password", json={"token": "inexistente", "newPassword": "nova-senha"}),
    )
    record(
        "reset-password senha curta",
        b.post("/auth/reset-password", json={"token": "t", "newPassword": "123"}),
    )
    record("google token inválido", b.post("/auth/google", json={"idToken": "lixo"}))

    def record_raw(name: str, status: int, body: object):
        out[name] = (status, body, {})

    run_workout_scenarios(b, access_token, record)
    run_body_scenarios(b, access_token, record)
    run_generation_scenarios(b, access_token, record, record_raw)

    if with_rate_limit:
        print(f"  ... {b.name}: aguardando a janela e estourando o rate limit")
        time.sleep(WINDOW)
        b.sent = []
        last = None
        for _ in range(11):
            last = b.client.post("/auth/login", json={"email": email, "password": "errada!!"})
        record(
            "rate limit (11ª requisição)",
            last,
            {"retry-after": last.headers.get("retry-after")},
        )
    return out


WORKOUT = {
    "name": "Peito",
    "code": "A",
    "schedule": "seg, qui",
    "tags": ["força"],
    "exercises": [
        {
            "name": "Supino",
            "muscle": "Peito",
            "restSeconds": 90,
            "sets": [{"reps": 10, "weight": 60, "done": None}, {"reps": 8, "weight": 62.5}],
        },
        {"name": "Crucifixo", "sets": [{"reps": 12, "weight": 20}]},
    ],
}


def run_workout_scenarios(b: Backend, token: str, record) -> None:
    """Treinos e sessões (passo 3). Ids e datas são mascarados (ver `_mask`).

    Os cenários de validação usam só campos de primeiro nível: o nome de campo aninhado difere
    (Spring `exercises[0].name`, FastAPI `exercises.0.name`). `days` fora de 1-3650 também
    diverge no corpo (o FastAPI inclui `fields`, D10), e aparece como DIFF esperado.
    `GET /workouts/progress` fica em `run_body_scenarios` (passo 4), após as sessões daqui.
    """
    call = b.call
    record("workouts sem token", call("GET", "/workouts"))
    record("workouts lista vazia", call("GET", "/workouts", token=token))
    r = call("POST", "/workouts", json=WORKOUT, token=token)
    record("workouts criar", r)
    created = r.json() if r.status_code == 200 else {}
    wid = created.get("id", 0)
    ex_id = (created.get("exercises") or [{}])[0].get("id", 0)
    record(
        "workouts criar mínimo",
        call("POST", "/workouts", json={"name": "B", "code": "B"}, token=token),
    )
    record(
        "workouts criar nome vazio",
        call("POST", "/workouts", json={"name": "", "code": "A"}, token=token),
    )
    record(
        "workouts criar code longo",
        call("POST", "/workouts", json={"name": "X", "code": "ABC"}, token=token),
    )
    record("workouts buscar", call("GET", f"/workouts/{wid}", token=token))
    record("workouts buscar inexistente", call("GET", "/workouts/99999999", token=token))
    record("workouts lista", call("GET", "/workouts", token=token))

    body = {
        "durationMinutes": 40,
        "notes": "x",
        "exercises": [
            {
                "exerciseId": ex_id,
                "sets": [
                    {"setIndex": 0, "weight": 62.5, "reps": 10, "done": True},
                    {"setIndex": 1, "done": True},
                    {"setIndex": 9, "done": True},
                    {"weight": 5},
                ],
            },
            {"exerciseId": 99999999, "sets": [{"setIndex": 0, "done": True}]},
        ],
    }
    record("sessão ok", call("POST", f"/workouts/{wid}/session", json=body, token=token))
    record("sessão sem exercises", call("POST", f"/workouts/{wid}/session", json={}, token=token))
    record(
        "sessão treino inexistente",
        call("POST", "/workouts/99999999/session", json=body, token=token),
    )
    record("workouts buscar após sessão (prev/done)", call("GET", f"/workouts/{wid}", token=token))
    record("progress após sessão", call("GET", "/workouts/progress", token=token))
    record("sessões recentes", call("GET", "/workouts/sessions/recent", token=token))
    record("sessões recentes days=1", call("GET", "/workouts/sessions/recent?days=1", token=token))
    record("sessões recentes days=0", call("GET", "/workouts/sessions/recent?days=0", token=token))
    record(
        "sessões recentes days=3651",
        call("GET", "/workouts/sessions/recent?days=3651", token=token),
    )

    new = {
        "name": "Costas",
        "code": "C",
        "exercises": [{"name": "Remada", "sets": [{"reps": 12, "weight": 40}]}],
    }
    record("workouts atualizar", call("PUT", f"/workouts/{wid}", json=new, token=token))
    record(
        "workouts atualizar inexistente", call("PUT", "/workouts/99999999", json=new, token=token)
    )
    record("workouts apagar", call("DELETE", f"/workouts/{wid}", token=token))
    record("workouts apagar de novo", call("DELETE", f"/workouts/{wid}", token=token))
    record("sessões após apagar o treino", call("GET", "/workouts/sessions/recent", token=token))


def _ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def run_body_scenarios(b: Backend, token: str, record) -> None:
    """Progress, medidas, fotos e metas (passo 4). Ids e `createdAt` são mascarados.

    Só campos de primeiro nível nas validações (o nome aninhado difere entre os backends).
    """
    call = b.call
    record("progress sem token", call("GET", "/workouts/progress"))

    # --- medidas ---
    record("medidas sem token", call("GET", "/body-measurements"))
    record("medidas lista vazia", call("GET", "/body-measurements", token=token))
    r = call(
        "POST",
        "/body-measurements",
        json={"weightKg": 82, "measuredAt": _ago(20), "note": "  inicio  "},
        token=token,
    )
    record("medida criar (note com trim)", r)
    mid = r.json().get("id", 0) if r.status_code == 201 else 0
    full = {
        "weightKg": 80.5,
        "heightCm": 178,
        "bodyFatPct": 18.2,
        "measuredAt": _ago(10),
        "note": "   ",
    }
    record("medida criar completa", call("POST", "/body-measurements", json=full, token=token))
    record(
        "medida criar peso fora da faixa",
        call(
            "POST", "/body-measurements", json={"weightKg": 19, "measuredAt": _ago(1)}, token=token
        ),
    )
    record(
        "medida criar data futura",
        call(
            "POST", "/body-measurements", json={"weightKg": 80, "measuredAt": _ago(-3)}, token=token
        ),
    )
    record("medida criar sem campos", call("POST", "/body-measurements", json={}, token=token))
    record("medidas lista (data decrescente)", call("GET", "/body-measurements", token=token))

    # --- metas (derivadas das medidas) ---
    record("metas lista vazia", call("GET", "/body-weight-goals", token=token))
    record(
        "meta criar (corte)",
        call("POST", "/body-weight-goals", json={"targetWeightKg": 78}, token=token),
    )
    record(
        "meta criar com data",
        call(
            "POST",
            "/body-weight-goals",
            json={"targetWeightKg": 90, "targetDate": _ago(-30)},
            token=token,
        ),
    )
    record(
        "meta criar data passada",
        call(
            "POST",
            "/body-weight-goals",
            json={"targetWeightKg": 70, "targetDate": _ago(1)},
            token=token,
        ),
    )
    record(
        "meta criar peso fora da faixa",
        call("POST", "/body-weight-goals", json={"targetWeightKg": 501}, token=token),
    )
    record("metas lista (derivados)", call("GET", "/body-weight-goals", token=token))
    hit_body = {"weightKg": 77.5, "measuredAt": _ago(0)}
    r = call("POST", "/body-measurements", json=hit_body, token=token)
    record("medida de hoje (vira baseline)", r)
    hit = r.json().get("id", 0) if r.status_code == 201 else 0
    record("metas lista (após medida de hoje)", call("GET", "/body-weight-goals", token=token))
    record("medida apagar a de hoje", call("DELETE", f"/body-measurements/{hit}", token=token))
    record("metas lista (após apagar a de hoje)", call("GET", "/body-weight-goals", token=token))
    record("medida apagar", call("DELETE", f"/body-measurements/{mid}", token=token))
    record("medida apagar de novo", call("DELETE", f"/body-measurements/{mid}", token=token))
    record("medida apagar inexistente", call("DELETE", "/body-measurements/99999999", token=token))
    record("meta apagar inexistente", call("DELETE", "/body-weight-goals/99999999", token=token))

    # --- fotos ---
    record("fotos sem token", call("GET", "/body-photos"))
    record("fotos lista vazia", call("GET", "/body-photos", token=token))
    url = "https://img.example.com/a.jpg"
    r = call(
        "POST",
        "/body-photos",
        json={"muscleGroup": " Peitoral ", "photoUrl": url, "capturedAt": _ago(5)},
        token=token,
    )
    record("foto criar (trim)", r)
    pid = r.json().get("id", 0) if r.status_code == 201 else 0
    base = {"photoUrl": url, "capturedAt": _ago(1)}
    record(
        "foto criar outro grupo",
        call("POST", "/body-photos", json={**base, "muscleGroup": "Costas"}, token=token),
    )
    record(
        "foto criar url http",
        call(
            "POST",
            "/body-photos",
            json={**base, "muscleGroup": "X", "photoUrl": "http://x.com/a.jpg"},
            token=token,
        ),
    )
    record(
        "foto criar data futura",
        call(
            "POST",
            "/body-photos",
            json={**base, "muscleGroup": "X", "capturedAt": _ago(-2)},
            token=token,
        ),
    )
    record(
        "foto criar grupo em branco",
        call("POST", "/body-photos", json={**base, "muscleGroup": "  "}, token=token),
    )
    record("fotos lista (data decrescente)", call("GET", "/body-photos", token=token))
    record(
        "fotos filtro sem diferenciar maiúsculas",
        call("GET", "/body-photos?muscleGroup=PEITORAL", token=token),
    )
    record("fotos filtro em branco", call("GET", "/body-photos?muscleGroup=%20", token=token))
    record(
        "fotos filtro sem resultado", call("GET", "/body-photos?muscleGroup=pernas", token=token)
    )
    record("foto apagar", call("DELETE", f"/body-photos/{pid}", token=token))
    record("foto apagar de novo", call("DELETE", f"/body-photos/{pid}", token=token))


GENERATION_REQUEST = {
    "level": "Intermediário",
    "goal": "Hipertrofia",
    "days": "4 dias",
    "equipment": "Academia completa",
    "duration": "60 min",
}
_JOB_STATUSES = {"PENDING", "PROCESSING", "DONE", "FAILED"}


def _job_shape(resp: httpx.Response) -> tuple[int, object]:
    """O status do job depende do ambiente (sem Kafka: FAILED na hora; com Kafka e worker:
    PENDING e depois DONE/FAILED), então compara só o formato: chaves e status válido."""
    try:
        body = resp.json()
    except ValueError:
        return resp.status_code, "<não-JSON>"
    if not isinstance(body, dict) or "status" not in body:
        return normalize(resp)
    return resp.status_code, {
        "keys": sorted(body),
        "status": "<status válido>" if body["status"] in _JOB_STATUSES else body["status"],
    }


def run_generation_scenarios(b: Backend, token: str, record, record_raw) -> None:
    """Geração de treino por IA (passo 5). Só **um** POST válido por backend: com o worker real
    no ar, cada POST vira uma chamada paga à Groq e conta na cota de 10/hora do usuário.

    O cenário de cota (429 com `Retry-After: 3600`) não está aqui por isso; ele é coberto pelos
    testes do FastAPI. "geração sem token" deve aparecer como DIFF esperado (401 x 403, D1).
    Para comparar o status de verdade, suba os dois backends com o mesmo Kafka e o mesmo worker.
    """
    call = b.call
    r = call("POST", "/workout-generation-jobs", json=GENERATION_REQUEST, token=token)
    record_raw("geração POST válido (202)", *_job_shape(r))
    job_id = r.json().get("id") if r.status_code == 202 else None
    if job_id is not None:
        r = call("GET", f"/workout-generation-jobs/{job_id}", token=token)
        record_raw("geração GET do próprio job", *_job_shape(r))
    record(
        "geração GET job inexistente",
        call("GET", "/workout-generation-jobs/999999999", token=token),
    )
    record("geração GET id não numérico", call("GET", "/workout-generation-jobs/abc", token=token))
    for field_name, bad in [
        ("level", "Expert"),
        ("goal", "Ficar monstro"),
        ("days", "4 dias extras"),
        ("equipment", "Elástico"),
        ("duration", "120 min"),
    ]:
        record(
            f"geração {field_name} fora da lista",
            call(
                "POST",
                "/workout-generation-jobs",
                json={**GENERATION_REQUEST, field_name: bad},
                token=token,
            ),
        )
    record("geração sem campos", call("POST", "/workout-generation-jobs", json={}, token=token))
    record("geração sem token", call("POST", "/workout-generation-jobs", json=GENERATION_REQUEST))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--spring", default="http://localhost:8080")
    ap.add_argument("--fastapi", default="http://localhost:8000")
    ap.add_argument("--rate-limit", action="store_true", help="inclui o cenário do 429")
    args = ap.parse_args()

    run_id = uuid.uuid4().hex[:10]
    spring, fastapi = Backend("spring", args.spring), Backend("fastapi", args.fastapi)
    try:
        print("Rodando cenários no Spring...")
        a = run_scenarios(spring, run_id, args.rate_limit)
        print("Rodando cenários no FastAPI...")
        f = run_scenarios(fastapi, run_id, args.rate_limit)
    except httpx.ConnectError as exc:
        print(f"Não consegui conectar: {exc}. Os dois backends estão no ar?")
        return 2

    diffs = 0
    print()
    for name in a:
        same = a[name] == f[name]
        diffs += not same
        print(f"[{'OK  ' if same else 'DIFF'}] {name}: spring={a[name][0]} fastapi={f[name][0]}")
        if not same:
            print(f"        spring : {a[name]}")
            print(f"        fastapi: {f[name]}")
    print(f"\n{len(a) - diffs}/{len(a)} cenários idênticos")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
