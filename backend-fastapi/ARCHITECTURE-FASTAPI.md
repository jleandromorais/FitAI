# Arquitetura do backend FastAPI

Este documento cobre **como** o `backend-fastapi/` é organizado e **por quê**. O contrato HTTP e o contrato Kafka são os do Spring (`../backend`). A arquitetura do produto como um todo está no [`ARCHITECTURE.md`](../ARCHITECTURE.md) da raiz, e o comparativo entre os dois backends no [`README-COMPARATIVO.md`](README-COMPARATIVO.md).

## Visão geral

```mermaid
flowchart LR
    FE[Frontend Next.js] -- HTTPS/JSON + JWT --> API[FastAPI]
    API -- asyncpg --> PG[(PostgreSQL 16<br/>fitai_fastapi)]
    API -- pedido --> K{{Kafka / Redpanda}}
    K -- pedido --> W[Worker Node<br/>inalterado]
    W -- prompt --> G[Groq]
    W -- resultado --> K
    K -- resultado --> API
    API -- auditoria --> K
    API -. idToken .-> GO[Google]
    API -. e-mail de reset .-> SG[SendGrid]
```

O Kafka é **opcional**. Sem `KAFKA_BOOTSTRAP_SERVERS`, a API sobe e funciona normalmente: a geração por IA responde 202 com o job `FAILED` (D18) e a auditoria vai só para o log.

## Camadas

```
app/
  api/routes/    # HTTP: um APIRouter por domínio (auth, workouts, body, generation, health). Sem regra de negócio.
  api/deps.py    # dependências: get_current_user (Bearer JWT -> User), get_clock (relógio UTC injetável)
  schemas/       # Pydantic v2: contratos de entrada e saída em camelCase, validação, exemplos do OpenAPI
  services/      # regras de negócio (AuthService, WorkoutService, progress, body, GenerationService, handle_result)
  repositories/  # acesso a dados com SQLAlchemy async; todo filtro por usuário fica na query
  models/        # 10 tabelas mapeadas (SQLAlchemy 2.0), espelho do Flyway V1..V8
  messaging/     # Kafka: fábrica e runtime (kafka.py), pedido de geração (generation.py), auditoria (audit.py)
  core/          # config, engine async, security, exceções e handlers, rate limit, clock, numbers (round1)
  main.py        # app, middlewares, routers, handlers, lifespan (Kafka) e o OpenAPI sem 422
alembic/         # 0001 (equivalente consolidado do Flyway V1..V8) e 0002 (users.token_version, só no FastAPI)
tests/           # pytest + httpx no Postgres real
scripts/         # contract_test.py: mesmos cenários contra o Spring e o FastAPI
```

Regras que valem em todas as camadas:
- **A rota é fina.** Ela recebe o body já validado, resolve as dependências e chama o serviço.
- **O serviço não conhece HTTP.** Ele lança exceções de domínio (`AppError`, `NotFoundError`, `UnauthorizedError`, `TooManyRequestsError`), e o handler global as traduz.
- **"Não existe" e "é de outro usuário" respondem o mesmo 404.** A consulta sempre filtra por `user_id`, nunca em memória.
- **Relógio injetável** (`get_clock`) em UTC. O Spring não tem essa abstração (dívida registrada no `ARCHITECTURE.md` original). Aqui o streak, a cota de geração e o `createdAt` da meta são testados com relógio fixo.

## Fluxo de uma requisição

```mermaid
sequenceDiagram
    participant C as Cliente
    participant M as Middlewares (CORS, rate limit)
    participant R as Router
    participant D as Depends
    participant S as Serviço
    participant DB as Postgres
    C->>M: POST /workouts (Bearer)
    M->>R: passa (rate limit só em /auth/*)
    R->>R: Pydantic valida o body (erro -> 400 {"error","fields"})
    R->>D: get_db (sessão por request), get_current_user (JWT -> User, senão 401)
    D->>DB: SELECT user por e-mail do token
    R->>S: WorkoutService(db, audit).create(req, user)
    S->>DB: INSERT ... e commit
    S-->>S: auditoria após o commit (melhor esforço)
    S-->>R: DTO
    R-->>C: 200 JSON camelCase
```

- `get_db` abre uma `AsyncSession` por request (`expire_on_commit=False`). O commit é explícito no serviço, no lugar do `@Transactional`.
- Relações são carregadas com `selectinload` nos repositórios. No SQLAlchemy async, um lazy load fora de contexto dá `MissingGreenlet`.
- O middleware de rate limit fica **dentro** do CORS, para que o 429 também saia com os headers CORS.

## Geração de treino por IA

```mermaid
sequenceDiagram
    autonumber
    participant FE as Frontend
    participant API as FastAPI (rota + GenerationService)
    participant DB as Postgres
    participant P as KafkaRequestPublisher
    participant K as Kafka
    participant W as Worker Node
    participant RC as ResultConsumer (lifespan)

    FE->>API: POST /workout-generation-jobs
    API->>DB: COUNT jobs do usuário na última hora
    alt 10 ou mais
        API-->>FE: 429 + Retry-After: 3600
    end
    API->>DB: INSERT job PENDING + COMMIT (D16: antes de publicar)
    API->>P: publish(evento)
    P->>K: send_and_wait(fitai.workout-generation-requested, key=jobId), timeout 5 s
    alt falhou (timeout, broker fora, sem Kafka)
        API->>DB: job FAILED (2ª transação)
    end
    API-->>FE: 202 {id, status, workouts:null, errorMessage}
    K->>W: pedido
    W->>W: chama a Groq e monta os treinos
    W->>K: fitai.workout-generation-result {jobId, userEmail, status, workouts, errorMessage, completedAt}
    K->>RC: mensagem
    RC->>DB: handle_result: SELECT ... FOR UPDATE, confere o dono (D17), grava DONE/FAILED, COMMIT
    loop polling
        FE->>API: GET /workout-generation-jobs/{id}
        API-->>FE: 200 PENDING ... DONE com workouts
    end
```

Peças e garantias:
- **`lifespan` (`app/main.py`):** sem bootstrap, guarda no `app.state` o publisher indisponível e o de log. Com bootstrap, cria o `KafkaRuntime`: um producer compartilhado, que conecta numa tarefa de fundo com backoff para que a API suba mesmo com o broker fora, e o `ResultConsumer`. No shutdown, cancela as tarefas e para o producer e o consumer.
- **As rotas obtêm os publishers por dependência** (`get_request_publisher`, `get_audit_publisher`), lidos do `app.state`. Os testes trocam por fakes com `dependency_overrides`.
- **`ResultConsumer` nunca morre em silêncio:** qualquer exceção é logada com traceback; o consumer é parado, recriado e reconectado com backoff de 1 s a 30 s. Um erro do handler numa mensagem só descarta aquela mensagem.
- **`handle_result` nunca lança.** JSON malformado, tombstone, `jobId` ausente, job inexistente, status desconhecido e e-mail divergente do dono são logados e descartados. Ele usa uma sessão própria do banco (não há request) e trava a linha com `FOR UPDATE`.
- **Entrega "pelo menos uma vez":** o offset é commitado automaticamente pelo aiokafka. Um resultado reprocessado reaplica o mesmo estado, o que é inofensivo.
- **Auditoria** (`KafkaAuditPublisher`): chave = e-mail, valor `{eventType, userEmail, occurredAt, details}`. Funciona como fire-and-forget: espera no máximo 2 s para a mensagem entrar no buffer do producer e não espera a confirmação; a falha vira `warning` e nunca quebra login, cadastro ou treino.
- **Segurança da conexão:** SASL_SSL com PLAIN só quando usuário e senha estão preenchidos; sem eles, PLAINTEXT (Redpanda local em `localhost:9092`).

## Autenticação

| Peça | Como funciona |
|---|---|
| Senha | BCrypt (lib `bcrypt`, custo 10), compatível com os hashes `$2a$` do Spring. De 6 a 72 bytes (D6). |
| Login | Sempre roda um BCrypt, contra um hash descartável quando o e-mail não existe ou a conta é só Google, para que o **tempo de resposta do login** não revele quais contas existem. O erro é sempre "Email ou senha incorretos." (401). Isso não impede toda enumeração: o `/auth/register` responde "Email já cadastrado." (400), como no Spring, então a existência de uma conta ainda é descobrível pelo cadastro (o rate limit de `/auth/*` só a torna lenta). |
| Access token | JWT HMAC com o algoritmo escolhido pelo tamanho do segredo, como no Spring (`Keys.hmacShaKeyFor`): HS256 abaixo de 48 bytes, HS384 de 48 a 63, HS512 a partir de 64. O frontend (`lib/auth-jwt.ts`, usado no `proxy.ts` e nas rotas de fotos) confere o token com a mesma regra e o **mesmo `JWT_SECRET`**. `sub` = e-mail e `ver` = `users.token_version`, validade padrão de 24 h (`JWT_EXPIRATION` em ms, como no Spring). Segredo próprio, só no `.env` (D2), com pelo menos 32 bytes; um valor que comece com `CHANGE` (como o placeholder do `.env.example`, que não serve para nenhum ambiente) é recusado e a app não sobe. `get_current_user` recusa token sem `ver` ou com `ver` diferente do banco. |
| Refresh token | Opaco (48 bytes aleatórios, base64url). No banco fica só o **SHA-256 em hex**. Um por usuário, trocado a cada login ou refresh; validade de 7 dias. |
| Reset de senha | Token opaco com o mesmo hash, validade de 30 min, enviado por e-mail pelo SendGrid. Sem `SENDGRID_API_KEY`, nada é enviado e o link vai para o log: com o token **mascarado** (6 caracteres + `...`), ou inteiro só quando `APP_ENV=development` foi definido explicitamente. Com `APP_ENV=production`, a app não sobe sem a chave. O reset troca a senha, apaga o token, **invalida o refresh e também os access tokens já emitidos** (incrementa `token_version`). O `forgot-password` responde sempre a mesma mensagem e envia o e-mail em segundo plano, o que **aproxima** o tempo de resposta dos dois casos (não foi medido; o ramo com conta faz um UPDATE a mais no banco). |
| Logout | `POST /auth/logout` (rota nova, o Spring não tem): exige o access token, incrementa `token_version` e apaga o refresh token; responde 204. Como há um refresh por usuário, encerra a sessão em todos os dispositivos. |
| Google | `google-auth` verifica o `idToken` (audience = `GOOGLE_CLIENT_ID`, obrigatório) e exige `email_verified`. O usuário é encontrado por `google_id` ou por e-mail; o `google_id` é vinculado se estiver vazio e a conta é recusada se ele divergir. |
| Rotas protegidas | `Depends(get_current_user)`: sem token, token inválido ou expirado, sem `ver` ou com `ver` antigo, ou usuário apagado dão sempre **401** (D1). |
| Rate limit | `/auth/*`: 10 requisições por 60 s por IP, em memória, com 429 e `Retry-After: 60`. `X-Forwarded-For` só é considerado com `TRUST_PROXY_HEADERS=true`. |
| `APP_ENV` | `development` (padrão), `test` ou `production`. Em `production`, a validação das settings exige `SENDGRID_API_KEY`. O link de reset completo no log exige `development` explícito, então um deploy que esqueça a variável não vaza o token. |

Tamanho das requisições de treino: `exercises` ≤ 50, `sets` ≤ 20 por exercício, `tags` ≤ 20 e `notes` da sessão ≤ 2000 caracteres (400 com `fields` acima disso). O Spring não limita.

A validade de 24 h do access token foi mantida porque o `lib/api.ts` do frontend só tenta o refresh ao receber 401. Reduzi-la (por exemplo para 15 min) é uma recomendação que reduz a janela de um token vazado, mas não foi aplicada.

## Tratamento de erros

Todo erro sai no formato do Spring, `{"error": "..."}`, por quatro handlers globais (`app/core/error_handlers.py`):

| Origem | Resposta |
|---|---|
| `AppError` e subclasses | status da exceção (400, 401, 404, 429) com a mensagem; `Retry-After` quando é `TooManyRequestsError` (60 no auth, 3600 na cota de geração) |
| `RequestValidationError` | **400** `{"error":"Dados inválidos.","fields":{campo: mensagem}}`; JSON malformado vira `{"error":"Corpo da requisição inválido."}` |
| `HTTPException` do Starlette | `{"error": detail}` com o status original (ex.: 404 de rota inexistente) |
| Qualquer outra exceção | **500** `{"error":"Erro interno. Tente novamente mais tarde."}`, com traceback só no log |

O FastAPI responderia 422 para erros de validação; aqui a resposta é sempre 400, e o OpenAPI foi ajustado para não anunciar o 422.

## Regra do `ARCHITECTURE.md` original: totais vêm de `WorkoutSession`

O `SetData` guarda só a **última** execução de cada série (`weight` e `prev`). A `WorkoutSession` tem **uma linha por sessão executada**. A regra do projeto, preservada aqui:

| Pergunta | Fonte |
|---|---|
| Ganho de carga por exercício (`currentWeight`, `prevWeight`, `delta`, `suggestion`) | `SetData` |
| Volume total e séries concluídas no histórico (`totalVolume`, `totalSetsCompleted`) | soma de `WorkoutSession` |
| Streak (`currentStreak`) | `executedAt` de **todas** as `WorkoutSession` |

Em `app/services/progress.py`, `build_progress` soma `WorkoutSession` (com `math.fsum`, próximo ao `DoubleStream.sum` do Java) para os totais, e usa as séries só para o que é por exercício e por treino (`volumePerWorkout`). O teste de regressão em `tests/test_progress_api.py` executa o mesmo treino 3 vezes e exige que o total some as 3 sessões. Esse é o bug que o `ARCHITECTURE.md` descreve como já corrigido no Spring.

## Testes e CI

- **Postgres real em todos os testes de integração**, sem SQLite nem H2: o schema é recriado pelo Alembic uma vez por sessão (`downgrade base` e `upgrade head`), e os usuários são apagados antes de cada teste (`DELETE` com cascata e reinício das sequências).
- **`httpx.AsyncClient` com `ASGITransport`**: as requisições passam pela app inteira (middlewares, handlers e dependências) sem abrir porta.
- **Serviços externos substituídos:** Google e SendGrid mockados; o publisher do Kafka é trocado por fakes via `dependency_overrides`; o relógio é fixado por `get_clock`.
- **Kafka sem broker:** os testes unitários do producer, do consumer, do runtime e do `lifespan` (`tests/test_messaging_kafka.py`) usam producers e consumers falsos (timeout, erro, queda de conexão, handler que lança).
- **Kafka com broker:** `tests/test_generation_kafka_integration.py`, marcado `integration`, roda só com `KAFKA_BOOTSTRAP_SERVERS` no ambiente do processo. Usa tópicos e grupo exclusivos por execução e o worker simulado por um produtor de teste.
- **Números (2026-11-27, Windows 11 com Postgres no Docker Desktop):** 374 testes + 1 pulado em ~50 s; com `KAFKA_BOOTSTRAP_SERVERS=localhost:9092`, 375 em ~50 s.
- **Contrato:** `scripts/contract_test.py` manda os mesmos cenários ao Spring e ao FastAPI e compara status e corpo normalizado. Fica fora da CI porque exige os dois no ar, e ainda não foi executado contra o Spring.
- **CI:** `.github/workflows/backend-fastapi.yml` dispara só com mudanças em `backend-fastapi/**` e roda Postgres 16, Python 3.11, `ruff check`, `ruff format --check`, `alembic upgrade head` e `pytest`. O teste `integration` é pulado lá (não há broker). O workflow ainda não rodou no GitHub.

## Limitações conhecidas

- O rate limit é em memória, por processo (como no Spring). Com vários workers, o limite se multiplica.
- A cota de geração não é atômica: contar e inserir são passos separados, como no Spring. Requisições simultâneas podem passar de 10.
- O consumer roda dentro da API (D14). Com várias instâncias, o grupo divide as partições, sem duplicar. Um processo separado fica como evolução.
- "Hoje" e as datas são em UTC (D7, D11). Uma sessão à noite no Brasil pode cair no dia seguinte.
- O Spring e o FastAPI usam o **mesmo grupo de consumo** por padrão. Se os dois estiverem no mesmo broker ao mesmo tempo, cada resultado vai para só um deles.
