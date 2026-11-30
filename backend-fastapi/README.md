# FitAI backend (FastAPI)

Migração incremental do backend Spring Boot (`../backend`). Hoje: infraestrutura, `GET /health`, autenticação (`/auth/*`), treinos/sessões (`/workouts/*`), progresso e streak
(`/workouts/progress`), evolução física (`/body-measurements`, `/body-photos`,
`/body-weight-goals`) e geração de treino por IA (`/workout-generation-jobs`, via Kafka e o worker
Node). Comparativo com o Spring: [README-COMPARATIVO.md](README-COMPARATIVO.md); arquitetura:
[ARCHITECTURE-FASTAPI.md](ARCHITECTURE-FASTAPI.md).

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

Preencha no `.env` pelo menos `JWT_SECRET` (mín. 32 bytes; gere com
`python -c "import secrets; print(secrets.token_urlsafe(48))"`). Não reutilize o segredo do Spring.
O placeholder `CHANGE_ME...` do `.env.example` é recusado: a app não sobe com ele. Para ver o link
de reset de senha inteiro no log (sem SendGrid), deixe `APP_ENV=development` no `.env`.

Bancos usados: `fitai_fastapi` (app) e `fitai_fastapi_test` (testes).

## Rotas

### Auth (`/auth`)

Todas `POST` e públicas (menos o logout), com o mesmo contrato do Spring. Erros saem como
`{"error": "..."}` (validação: 400 com `{"error":"Dados inválidos.","fields":{...}}`).

| Rota | Body | Resposta 200 |
|---|---|---|
| `/auth/register` | `{name, email, password}` | `{token, refreshToken, name, email}` |
| `/auth/login` | `{email, password}` | igual |
| `/auth/google` | `{idToken}` | igual |
| `/auth/refresh` | `{refreshToken}` | igual (novo access e novo refresh) |
| `/auth/forgot-password` | `{email}` | `{message}` (sempre, exista o e-mail ou não) |
| `/auth/reset-password` | `{token, newPassword}` | `{message}` |
| `/auth/logout` | sem body, exige `Authorization: Bearer <token>` | **204** sem corpo |

- `POST /auth/logout` é **rota nova** (o Spring não tem; o frontend ainda não a usa): invalida todos
  os access tokens do usuário e apaga o refresh token (vale para todos os dispositivos).
- O access token tem o claim `ver` (`users.token_version`); o reset de senha e o logout incrementam
  a versão, e tokens antigos ou sem `ver` passam a dar 401.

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
- Limites (o Spring não tem): até 50 `exercises`, 20 `sets` por exercício, 20 `tags` e 2000
  caracteres em `notes`; acima disso, 400 com `fields`.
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

### Geração de treino por IA (`/workout-generation-jobs`, exigem Bearer)

| Rota | Resposta |
|---|---|
| `POST /workout-generation-jobs` | **202** `{id, status, workouts, errorMessage}` com o job `PENDING` |
| `GET /workout-generation-jobs/{id}` | 200, mesmo formato (polling); 404 se não existe ou é de outro usuário |

- Body: `level` (`Iniciante`, `Intermediário`, `Avançado`), `goal` (`Hipertrofia`, `Força`,
  `Resistência`, `Emagrecimento`), `days` (`3 dias` a `6 dias`), `equipment` (`Academia completa`,
  `Halteres + barra`, `Apenas peso corporal`) e `duration` (`30 min`, `45 min`, `60 min`,
  `90 min`). Listas fechadas, com o texto inteiro (defesa contra injeção no prompt da Groq).
- `workouts` só vem em `DONE` (formato do `WorkoutRequest`) e `errorMessage` só em `FAILED`.
- Cota: 10 jobs por usuário por hora, contada no banco: o 11º dá **429** com `Retry-After: 3600`.
- Fluxo: o job é gravado `PENDING` e **commitado antes** de publicar o pedido no Kafka (D16); o
  worker Node chama a Groq e devolve o resultado por outro tópico, aplicado pelo consumer da app.
  Se a publicação falhar (broker fora, timeout de 5 s, Kafka não configurado), o job já volta
  `FAILED` com 202.

### Regras de segurança

- `/auth/*` tem rate limit de 10 requisições por 60 s por IP (429 + `Retry-After: 60`), em memória.
- Rotas protegidas usam `Depends(get_current_user)` (`app/api/deps.py`): sem token ou token
  inválido responde **401** (o Spring tende a 403).
- Senhas: 6 a 72 bytes (BCrypt ignora o excedente; acima disso responde 400, restrição nova).
- Refresh e reset tokens são opacos; só o hash SHA-256 vai para o banco. O reset invalida o refresh
  e os access tokens já emitidos (`token_version`).
- O access token continua valendo 24 h, porque o `lib/api.ts` do frontend só tenta o refresh em
  401. Reduzir a validade é recomendado, mas não foi feito.

## Kafka / Redpanda (opcional)

Sem `KAFKA_BOOTSTRAP_SERVERS` a app sobe e funciona normalmente: o `POST` de geração devolve 202
com o job `FAILED` e a auditoria só vai para o log (D18). Para ligar a mensageria localmente com
o Redpanda do `docker-compose.yml` da raiz:

```powershell
cd ..; docker compose up -d postgres redpanda; cd backend-fastapi
# no .env: KAFKA_BOOTSTRAP_SERVERS=localhost:9092   (sem SASL contra o Redpanda local)
uvicorn app.main:app --reload
```

O endereço do host é `localhost:9092`: o compose publica a porta 9092 do host no listener
`external` do container (19092), que se anuncia como `localhost:9092`. Containers do próprio
compose usam `redpanda:9092`.

- O `lifespan` (`app/main.py`) sobe um producer compartilhado e o consumer do tópico de
  resultado como tarefa de fundo, e os encerra no shutdown. O producer conecta em segundo plano
  com backoff: a app sobe mesmo com o broker fora e passa a publicar quando ele voltar.
- O consumer (grupo `fitai-backend-workout-results`) nunca morre: qualquer erro é logado e ele
  reconecta com backoff de 1 s a 30 s; mensagem malformada é descartada com log.
- Auditoria (`user.registered`, `user.login`, `workout.*`) vai para `fitai.audit-events` com
  chave = e-mail. É melhor esforço: falha vira `warning` e nunca quebra login ou cadastro.
- Para processar os pedidos de verdade, rode o worker (`../worker`, precisa da chave da Groq) no
  mesmo broker. Sem worker, os jobs ficam `PENDING`.
- Em produção (broker gerenciado), preencha `KAFKA_SASL_USERNAME` e `KAFKA_SASL_PASSWORD`: com os
  dois, a conexão usa SASL_SSL com PLAIN; sem eles, PLAINTEXT.

## Variáveis de ambiente

| Variável | Descrição |
|---|---|
| `DATABASE_URL` / `TEST_DATABASE_URL` | Postgres da app / dos testes |
| `CORS_ALLOWED_ORIGINS` | Lista JSON de origens permitidas |
| `APP_ENV` | `development` (padrão), `test` ou `production`. Em `production` a app não sobe sem `SENDGRID_API_KEY`. O link de reset inteiro só vai para o log com `development` definido explicitamente |
| `JWT_SECRET` | Segredo do JWT (obrigatório, mín. 32 bytes; valor começando com `CHANGE` é recusado). O algoritmo segue o tamanho (HS256/384/512, como no Spring), e o frontend precisa do **mesmo valor** na variável `JWT_SECRET` dele |
| `JWT_EXPIRATION` / `JWT_REFRESH_EXPIRATION` | Validade em ms (padrão 24h / 7 dias) |
| `GOOGLE_CLIENT_ID` | Audience do idToken do Google (vazio = login Google recusado) |
| `SENDGRID_API_KEY` / `SENDGRID_FROM` | E-mail de reset via SendGrid. Obrigatória com `APP_ENV=production`. Sem chave, nada é enviado e o link vai para o log com o token mascarado (inteiro só com `APP_ENV=development` explícito) |
| `FRONTEND_URL` | Base do link de reset (`/reset-senha?token=...`) |
| `TRUST_PROXY_HEADERS` | `true` só atrás de proxy confiável (usa `X-Forwarded-For` no rate limit) |
| `KAFKA_BOOTSTRAP_SERVERS` | Broker Kafka (`localhost:9092` com o Redpanda do compose). Vazio = sem Kafka |
| `KAFKA_SASL_USERNAME` / `KAFKA_SASL_PASSWORD` | Credenciais SASL/PLAIN (só em broker gerenciado; liga SASL_SSL) |
| `KAFKA_WORKOUT_GEN_REQUESTED_TOPIC` / `KAFKA_WORKOUT_GEN_RESULT_TOPIC` | Tópicos do pedido e do resultado (padrões iguais aos do Spring) |
| `KAFKA_WORKOUT_GEN_CONSUMER_GROUP` | Grupo do consumer do resultado (padrão `fitai-backend-workout-results`) |
| `KAFKA_AUDIT_TOPIC` | Tópico de auditoria (padrão `fitai.audit-events`) |

## Como testar

```powershell
pytest          # roda contra o Postgres real; recria o schema do banco de teste
ruff check .
ruff format .
```

A suíte padrão nunca fala com um broker (o `conftest.py` zera `KAFKA_BOOTSTRAP_SERVERS`); o
teste de ida e volta com o Redpanda é marcado `integration` e é pulado sem a variável no
**ambiente do processo** (o `.env` não conta):

```powershell
docker compose up -d postgres redpanda          # na pasta da raiz
$env:KAFKA_BOOTSTRAP_SERVERS="localhost:9092"
pytest -m integration                            # só o teste com Redpanda
pytest                                           # tudo, incluindo ele
```

Ele usa tópicos e grupo exclusivos por execução (`it-<uuid>.*`), sobe o `lifespan` real, faz o
`POST`, confere o pedido no tópico, simula o worker publicando `DONE` e espera o `GET` mostrar
`DONE`. O worker real e a Groq não entram (precisam da chave).

Teste de contrato contra o Spring (fora da CI; exige os dois backends no ar):

```powershell
python scripts/contract_test.py --spring http://localhost:8080 --fastapi http://localhost:8000
```

(O Spring do compose fica em `http://localhost:8081`.) Os cenários de geração fazem um único
`POST` válido por backend; com o worker real no ar, isso vira uma chamada à Groq.

CI: `.github/workflows/backend-fastapi.yml` (ruff, alembic e pytest com Postgres 16), só dispara
com mudanças em `backend-fastapi/`.

## Deploy no Railway

Arquivos: [`Dockerfile`](Dockerfile) (2 estágios, Python 3.11 slim, só dependências de runtime,
usuário `app` uid 10001), [`.dockerignore`](.dockerignore) (sem `.env*`, `.venv`, `tests/`,
`scripts/`, caches) e [`railway.json`](railway.json). Imagem testada localmente: ~90 MB
comprimida; `alembic upgrade head` e `GET /health` 200 dentro do container. **O deploy real
no Railway ainda não foi feito.**

> **Config as Code depreciado.** A doc oficial do Railway (consultada em 2026-11-28) diz que o
> `railway.json` está depreciado, que "serviços novos não podem aderir" e que os arquivos deixam
> de ser lidos em **2027-01-01** (o substituto é o Infrastructure as Code, `.railway/railway.ts`
> via CLI). O `railway.json` fica como referência dos valores; **configure os mesmos valores no
> painel** (passo 4), que é o que vale com certeza.

### Passo a passo

1. **Projeto:** no Railway, *New Project* → *Empty Project*.
2. **Banco:** *+ New* → *Database* → *PostgreSQL*. O serviço se chama `Postgres` (o nome é usado
   na referência `${{Postgres.DATABASE_URL}}`; se renomear, ajuste a referência).
3. **Serviço da API:** *+ New* → *GitHub Repo* → este repositório. Em *Settings*:
   - **Root Directory:** `backend-fastapi` (o monorepo tem `backend/`, `frontend/`, `worker/`).
   - **Watch Paths:** `/backend-fastapi/**` (mudança no frontend ou no Spring não redeploya).
   - O Railway detecta o `Dockerfile` da pasta e usa o builder Dockerfile.
4. **Deploy (no painel, em *Settings → Deploy*):**
   - **Pre-deploy Command:** `alembic upgrade head` (roda a cada deploy, antes de trocar a
     versão; se falhar, o deploy não sobe). Sem isso, a app sobe contra um banco vazio.
   - **Healthcheck Path:** `/health` (faz `SELECT 1`: valida a app e a conexão com o banco).
   - **Restart Policy:** *On Failure*, 5 tentativas.
   - Não defina *Custom Start Command*: o `CMD` do `Dockerfile` já usa o `$PORT` do Railway.
   - Se o painel oferecer *Config File Path* e quiser usar o `railway.json`: o caminho **não
     segue o Root Directory**, tem de ser absoluto: `/backend-fastapi/railway.json`.
5. **Variáveis** (*Variables* do serviço da API; tabela abaixo).
6. **Domínio:** *Settings → Networking → Generate Domain* (gera `https://<nome>.up.railway.app`).

### Variáveis

| Variável | Valor | Observação |
|---|---|---|
| `APP_ENV` | `production` | Exige `SENDGRID_API_KEY`; o token de reset nunca vai inteiro para o log |
| `DATABASE_URL` | `${{Postgres.DATABASE_URL}}` | Referência ao Postgres do projeto (rede privada `*.railway.internal`). O Railway entrega `postgresql://`; a app troca o esquema por `postgresql+asyncpg://` (`normalize_database_url`, também no `alembic/env.py`) |
| `JWT_SECRET` | novo, gerado com `python -c "import secrets; print(secrets.token_urlsafe(48))"` | Nunca o do Spring nem o do `.env` local. Mín. 32 bytes; começar com `CHANGE` é recusado. **O mesmo valor vai no `JWT_SECRET` da Vercel** (ambiente que aponta para esta API): o `proxy.ts` e as rotas de fotos conferem o token no próprio Next |
| `SENDGRID_API_KEY` | chave do SendGrid (nova, depois da rotação) | Obrigatória em produção (a app não sobe sem ela) |
| `SENDGRID_FROM` | remetente verificado no SendGrid | Sem ela o envio falha |
| `CORS_ALLOWED_ORIGINS` | `["https://<seu-frontend>.vercel.app"]` | **Lista JSON**; inclua o domínio de preview que for usar (sem barra no fim). Não aceita curinga |
| `FRONTEND_URL` | `https://<seu-frontend>.vercel.app` | Base do link de reset de senha |
| `GOOGLE_CLIENT_ID` | o client id do OAuth do Google | Inclua o domínio do frontend nas origens autorizadas do client no Google Cloud |
| `TRUST_PROXY_HEADERS` | `true` | Sem isso todo mundo cai no mesmo balde do rate limit (o IP da conexão é o do proxy). Ver "IP do cliente" abaixo |
| `KAFKA_BOOTSTRAP_SERVERS` e `KAFKA_SASL_*` | opcionais | Vazio = sem Kafka: a geração por IA responde 202 com `FAILED` e a auditoria só loga |

Não defina `PORT` (o Railway injeta). `FORWARDED_ALLOW_IPS` é opcional (padrão `*`, ver abaixo).

> **Kafka: não divida broker e grupo com o Spring.** Se usar um broker gerenciado, o FastAPI e o
> Spring não podem estar no **mesmo grupo de consumo** (`fitai-backend-workout-results`) do
> mesmo broker: cada resultado iria para só um dos dois, e o outro nunca acharia o job no próprio
> banco. Use um broker separado ou troque `KAFKA_WORKOUT_GEN_CONSUMER_GROUP` e os tópicos
> (`KAFKA_*_TOPIC`), com um worker apontando para eles.

**SSL do Postgres:** pela rede privada (`${{Postgres.DATABASE_URL}}`) não é preciso SSL. Se um dia
usar a URL pública (`DATABASE_PUBLIC_URL`, TCP proxy), o asyncpg já tenta SSL por padrão
(`prefer`); para exigir, acrescente `?ssl=require` à URL.

### IP do cliente (rate limit) e proxy

- O `CMD` roda o uvicorn com `--proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}"`.
  O Railway não publica os IPs do edge e o container só recebe HTTP pelo edge (ou pela rede
  privada do projeto), então não há uma lista fixa a confiar. Com isso o uvicorn aceita o
  `X-Forwarded-Proto: https` do edge (URLs geradas com `https`).
- Efeito colateral: com `*`, o uvicorn usa o **primeiro** valor do `X-Forwarded-For` como
  `request.client`, e esse valor pode vir do cliente. Nada de segurança usa o `request.client`
  quando `TRUST_PROXY_HEADERS=true`: o rate limit lê o **último** valor do `X-Forwarded-For`
  direto do header (`app/core/rate_limit.py`).
- O que se sabe do edge: a doc oficial só garante o `X-Real-IP` (IP do cliente), o
  `X-Forwarded-Proto` (sempre `https`) e o `X-Forwarded-Host`. O comportamento do
  `X-Forwarded-For` **não está documentado**; respostas da equipe no fórum dizem ora que o edge
  sobrescreve o header, ora que acrescenta o IP real no fim. Nos dois casos o **último** valor é
  o IP que o edge viu, então o comportamento atual é correto. Se um CDN ficar na frente do
  Railway, o último valor pode virar o IP do CDN (vários usuários no mesmo balde; não permite
  burlar o limite). Ler o `X-Real-IP` seria o contrato documentado: proposta registrada como
  D19 no `plano.md`, **não implementada**.

### Como conferir

- **Logs do deploy:** a etapa de pre-deploy deve mostrar `Running upgrade ... -> 0001` e
  `-> 0002` no primeiro deploy (depois, só `Context impl PostgresqlImpl`).
- `curl https://<nome>.up.railway.app/health` → `{"status":"ok"}` (200). 500 aqui = banco.
- `https://<nome>.up.railway.app/docs` abre o OpenAPI.
- Se a app não subir: os logs mostram a variável recusada (`JWT_SECRET`, `SENDGRID_API_KEY`
  com `APP_ENV=production`, esquema do `DATABASE_URL`) sem repetir o valor.

### Apontar o frontend (Vercel)

Teste primeiro num ambiente de **Preview**, sem mexer em produção (que segue no Spring do Render):

1. Na Vercel, *Settings → Environment Variables*: `NEXT_PUBLIC_API_URL` =
   `https://<nome>.up.railway.app` só no ambiente **Preview** (de preferência restrito a uma
   branch, por exemplo `feat/fastapi-backend`).
2. Como é `NEXT_PUBLIC_*`, o valor entra no build: faça um redeploy do preview.
3. Coloque o domínio desse preview em `CORS_ALLOWED_ORIGINS` (e em `FRONTEND_URL`, se for testar
   o reset) no Railway. Os previews da Vercel mudam de URL a cada deploy; use o domínio fixo da
   branch (`<projeto>-git-<branch>-<time>.vercel.app`).
4. Passe por login, treino, sessão, progresso, medidas e fotos. Os usuários do Spring não existem
   no banco novo: cadastre um usuário de teste.

## Estrutura

```
app/
  main.py          # app FastAPI, CORS, routers, lifespan (Kafka) e OpenAPI sem 422
  api/routes/      # endpoints (health, auth, workouts, body, generation); api/deps.py = get_current_user, get_clock
  core/            # config, engine async, security (BCrypt/JWT), erros, rate limit, clock, numbers (round1)
  models/          # SQLAlchemy 2.0 (10 tabelas)
  schemas/         # Pydantic v2
  services/        # auth, workouts, progress (streak), body, generation (enqueue/handle_result), google, email
  repositories/    # acesso a dados (user, workout, session, body, generation)
  messaging/       # kafka.py (fábrica, consumer, runtime), generation.py e audit.py (publishers)
scripts/           # contract_test.py (Spring x FastAPI)
alembic/           # migrations (0001 = Flyway V1..V8 consolidado; 0002 = users.token_version)
tests/             # pytest + httpx
plano.md           # plano e decisões
README-COMPARATIVO.md, ARCHITECTURE-FASTAPI.md
Dockerfile, .dockerignore, railway.json   # deploy (Railway)
```
