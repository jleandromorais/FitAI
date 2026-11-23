# FitAI backend (FastAPI)

Migração incremental do backend Spring Boot (`../backend`). Hoje: infraestrutura, `GET /health`, autenticação (`/auth/*`), treinos/sessões (`/workouts/*`), progresso e streak
(`/workouts/progress`) e evolução física (`/body-measurements`, `/body-photos`,
`/body-weight-goals`).

## Como rodar

Requisitos: Python 3.11+ e o Postgres do `docker-compose.yml` da raiz (porta 5434).

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -e ".[dev]"
copy .env.example .env        # ajuste a senha (URL-encode caracteres especiais)
alembic upgrade head
uvicorn app.main:app --reload
```

- Health: http://localhost:8000/health
- Docs (OpenAPI): http://localhost:8000/docs

Preencha no `.env` pelo menos `JWT_SECRET` (mín. 32 caracteres; gere com
`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Não reutilize o segredo do Spring.

Bancos usados: `fitai_fastapi` (app) e `fitai_fastapi_test` (testes).

## Rotas

### Auth (`/auth`)

Todas `POST`, públicas, com o mesmo contrato do Spring. Erros saem como `{"error": "..."}`
(validação: 400 com `{"error":"Dados inválidos.","fields":{...}}`).

| Rota | Body | Resposta 200 |
|---|---|---|
| `/auth/register` | `{name, email, password}` | `{token, refreshToken, name, email}` |
| `/auth/login` | `{email, password}` | igual |
| `/auth/google` | `{idToken}` | igual |
| `/auth/refresh` | `{refreshToken}` | igual (novo access e novo refresh) |
| `/auth/forgot-password` | `{email}` | `{message}` (sempre, exista o e-mail ou não) |
| `/auth/reset-password` | `{token, newPassword}` | `{message}` |

### Treinos e sessões (`/workouts`, exigem `Authorization: Bearer <token>`)

| Rota | Resposta |
|---|---|
| `GET /workouts` | 200, lista de treinos do usuário |
| `GET /workouts/{id}` | 200, treino (404 se não existe ou é de outro usuário) |
| `POST /workouts` | 200 (não 201, como no Spring), treino criado |
| `PUT /workouts/{id}` | 200, treino substituído |
| `DELETE /workouts/{id}` | 204 (apaga exercícios, séries, tags e sessões) |
| `POST /workouts/{id}/session` | 200 `{setsCompleted, totalVolume, durationMinutes}` |
| `GET /workouts/sessions/recent?days=30` | 200, sessões mais recentes primeiro (`days` de 1 a 3650) |
| `GET /workouts/progress` | 200, progresso global, evolução por exercício, sugestão de carga e streak |

- JSON em camelCase; campos nulos aparecem como `null`. `duration` = séries x 3, `volume` com 1 casa
  decimal, `lastDone` sempre `null` (o Spring também nunca o preenche).
- **Particularidade do `PUT`:** substitui tudo. Exercícios e séries são apagados e recriados, então
  **os ids deles mudam** a cada atualização (igual ao Spring). Guarde só o id do treino.
- Na sessão, `exerciseId` ou `setIndex` inválidos são ignorados (com `warning` no log); `notes` é
  aceito e ignorado. `executedAt` é gravado em UTC, sem fuso.
- `days` fora de 1-3650 responde 400 `{"error":"Dados inválidos.","fields":{"days":...}}` (o Spring
  não manda `fields`).

### Progresso (`GET /workouts/progress`)

Resposta: `totalVolume`, `totalSetsCompleted`, `totalWorkouts`, `volumePerWorkout[]` (por treino, em
ordem de id crescente), `workoutLabels[]`, `exercises[]` (`name, muscle, currentWeight, prevWeight,
delta, totalSets, volume, suggestion`) e `currentStreak`.

- Os totais globais **somam `WorkoutSession`**, nunca `SetData` (que guarda só a última sessão).
  `volumePerWorkout` e `exercises` vêm das séries feitas de cada treino: conceito diferente do total.
- Exercícios de mesmo nome (sem diferenciar maiúsculas) viram uma entrada só, e a existente só é
  trocada quando o novo `currentWeight` é estritamente maior. Ordenados por `delta` decrescente.
- `suggestion`: `null` sem peso anterior; `"subir_carga"` se todas as séries foram feitas e o peso
  não mudou; `"manter_carga"` se alguma série ficou sem fazer. Nunca sugere reduzir.
- **Streak:** dias agendados vêm do texto livre `schedule` (`seg, qui`, `Seg · Qui`, `Sáb`...). Anda
  de hoje para trás: dia fora do schedule é pulado; dia agendado com sessão soma 1; hoje agendado e
  sem sessão não quebra; dia agendado passado sem sessão quebra. Usa todo o histórico.
- **Fuso (D11):** "hoje", o dia das sessões e as validações de data usam **UTC**. Quem treina à noite
  no Brasil (UTC-3) pode ver uma sessão depois das 21h cair no dia seguinte e distorcer o streak
  (o Spring tem o mesmo problema se o servidor roda em UTC). A correção real é o frontend enviar o fuso.
- Todo valor com 1 casa usa `round1` (`app/core/numbers.py`), que reproduz o `Math.round` do Java
  (meio para cima: 2,25 vira 2,3), diferente do `round()` do Python.

### Evolução física (exigem Bearer; "não existe" e "é de outro usuário" dão sempre 404)

| Rota | Resposta |
|---|---|
| `POST /body-measurements` | **201**, medida (`weightKg` 20-500, `heightCm` 50-260 opc., `bodyFatPct` 1-70 opc., `measuredAt` não futura, `note` até 280, com trim) |
| `GET /body-measurements` | 200, por `measuredAt` decrescente |
| `DELETE /body-measurements/{id}` | 204 (404 "Medida não encontrada.") |
| `POST /body-photos` | **201**, foto (`muscleGroup` até 50, `photoUrl` só `https://` até 2048, `capturedAt` não futura) |
| `GET /body-photos?muscleGroup=` | 200, por `capturedAt` decrescente; filtro sem diferenciar maiúsculas, vazio = tudo |
| `DELETE /body-photos/{id}` | 204 (404 "Foto não encontrada.") |
| `POST /body-weight-goals` | **201**, meta (`targetWeightKg` 20-500, `targetDate` opc. e não passada) |
| `GET /body-weight-goals` | 200, por `createdAt` decrescente, com os derivados |
| `DELETE /body-weight-goals/{id}` | 204 (404 "Meta não encontrada.") |

- O backend só guarda a URL da foto; o upload da imagem é do frontend (storage externo).
- **Meta de peso:** `startWeightKg`, `currentWeightKg`, `direction` (`cut`/`bulk`/`null`), `achieved`
  e `achievedOn` são **derivados na leitura a partir das medidas e nunca gravados**: apagar a medida
  que atingiu a meta desfaz o `achieved`. `createdAt` sai como instante UTC com `Z`.

### Regras de segurança

- `/auth/*` tem rate limit de 10 requisições por 60 s por IP (429 + `Retry-After: 60`), em memória.
- Rotas protegidas usam `Depends(get_current_user)` (`app/api/deps.py`): sem token ou token
  inválido responde **401** (o Spring tende a 403).
- Senhas: 6 a 72 bytes (BCrypt ignora o excedente; acima disso responde 400, restrição nova).
- Refresh e reset tokens são opacos; só o hash SHA-256 vai para o banco. Reset invalida o refresh.

## Variáveis de ambiente

| Variável | Descrição |
|---|---|
| `DATABASE_URL` / `TEST_DATABASE_URL` | Postgres da app / dos testes |
| `CORS_ALLOWED_ORIGINS` | Lista JSON de origens permitidas |
| `JWT_SECRET` | Segredo HS256 (obrigatório, mín. 32 caracteres) |
| `JWT_EXPIRATION` / `JWT_REFRESH_EXPIRATION` | Validade em ms (padrão 24h / 7 dias) |
| `GOOGLE_CLIENT_ID` | Audience do idToken do Google (vazio = login Google recusado) |
| `SENDGRID_API_KEY` / `SENDGRID_FROM` | E-mail de reset via SendGrid. Sem chave, só loga o link (dev) |
| `FRONTEND_URL` | Base do link de reset (`/reset-senha?token=...`) |
| `TRUST_PROXY_HEADERS` | `true` só atrás de proxy confiável (usa `X-Forwarded-For` no rate limit) |

## Como testar

```powershell
pytest          # roda contra o Postgres real; recria o schema do banco de teste
ruff check .
ruff format .
```

Teste de contrato contra o Spring (fora da CI; exige os dois backends no ar):

```powershell
python scripts/contract_test.py --spring http://localhost:8080 --fastapi http://localhost:8000
```

CI: `.github/workflows/backend-fastapi.yml` (ruff, alembic e pytest com Postgres 16), só dispara
com mudanças em `backend-fastapi/`.

## Estrutura

```
app/
  main.py          # app FastAPI, CORS, routers
  api/routes/      # endpoints (health, auth, workouts, body); api/deps.py = get_current_user, get_clock
  core/            # config, engine async, security (BCrypt/JWT), erros, rate limit, clock, numbers (round1)
  models/          # SQLAlchemy 2.0 (10 tabelas)
  schemas/         # Pydantic v2
  services/        # auth, workouts, progress (streak), body (medidas/fotos/metas), google, email
  repositories/    # acesso a dados (user, workout, session, body)
  messaging/       # AuditPublisher (só loga; Kafka no passo 5)
scripts/           # contract_test.py (Spring x FastAPI)
alembic/           # migrations (0001 = Flyway V1..V8 consolidado)
tests/             # pytest + httpx
plano.md           # plano e decisões
```
