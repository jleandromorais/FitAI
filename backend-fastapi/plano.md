# Plano da migração FitAI: Spring Boot → FastAPI

Objetivo: portfólio · Pasta: `backend-fastapi/` (o Spring em `backend/` fica intocado) · Última atualização: 2026-11-22

## Visão geral

| Passo | Tema | Status |
|---|---|---|
| 1 | Esqueleto: config, banco async, Alembic, schema, `/health` | ✅ Concluído (2026-11-22) |
| 2 | Autenticação (`/auth`, JWT, Google, rate limit) + CI | 🟡 Implementado (2026-11-22); falta validar a CI no GitHub e o contrato contra o Spring |
| 3 | Workouts e sessions | 🟡 Implementado (2026-11-22); falta rodar o script de contrato contra o Spring |
| 4 | Progress, streak, medidas, fotos e metas | 🟡 Implementado (2026-11-22); falta rodar o script de contrato contra o Spring |
| 5 | Geração de treino por IA + mensageria Kafka | 📝 Plano pronto, para 2026-11-23 |
| 6 | Rotação de segredos e README comparativo Spring × FastAPI | ⏳ Pendente |

## Pendências globais

- ~~Registrar as decisões no Obsidian~~ — descartado: o `plano.md` é o registro oficial (decisão do Leandro, 2026-11-22)
- [ ] **Rotacionar segredos expostos** no Spring e no compose: chave do SendGrid, `jwt.secret` e senha do Postgres. Fazer antes de publicar o repositório. Nenhum deles é copiado para o FastAPI.
- [ ] Silenciar o aviso do alembic (`path_separator = os` no `alembic.ini`)
- [ ] O agente `leandro-fit` ([.claude/agents/leandro-fit.md](../.claude/agents/leandro-fit.md)) só é carregado em uma sessão nova. Nesta sessão o mesmo prompt rodou num agente genérico.

## O que só você pode fazer (ações manuais)

O agente não commita, não mexe em contas externas e não roda o Spring. Estes itens são seus, na ordem sugerida.

### Agora (antes de continuar)
- [ ] **Criar uma branch nova para a migração.** Você está em `chore/readme-preview-e-licenca`, que é de outro assunto. Sugestão: `git switch -c feat/fastapi-backend`.
- [ ] **Revisar e commitar o que já existe** (`git status` mostra `backend-fastapi/` e `.github/workflows/backend-fastapi.yml` como não rastreados). Sugestão de 4 commits, um por passo. As mensagens estão no Histórico e nas respostas dos passos 3 e 4. O `.env` e o `.venv` já estão no `.gitignore`.
- [ ] **Conferir antes do commit** que `git status` não lista `backend-fastapi/.env` e que `git diff --cached | grep -i "password\|secret\|api_key"` não mostra valores reais.
- [ ] Observação: a pasta `.claude/` está no `.gitignore` da raiz, então o `leandro-fit.md` **não vai para o repositório**. Se quiser mostrá-lo no portfólio, tire `.claude/agents/` da regra ou copie o arquivo para `docs/`.

### Para validar o que o agente não consegue (CI e contrato)
- [ ] **Subir o repositório e ver o CI rodar** (`.github/workflows/backend-fastapi.yml`). Se falhar, cole o log aqui.
- [ ] **Rodar o contrato contra o Spring:** subir o Spring (porta 8081) e o FastAPI (porta 8000) e executar `scripts/contract_test.py` apontando para os dois. Revisar os `DIFF`. Os esperados são: 401 contra 403 sem token, `fields` no 400 de `days`, nomes de campos aninhados (`exercises.0.name` contra `exercises[0].name`) e o formato de data/hora.
- [ ] **Testar o frontend contra o FastAPI:** trocar `NEXT_PUBLIC_API_URL` para `http://localhost:8000` e passar por login, criar treino, executar sessão, progresso, medidas e fotos. Rodar também o Playwright (`frontend/e2e`). Anotar qualquer tela que quebre.
- [ ] **Testar o login do Google com um token real** (só foi testado com mock).

### Antes de tornar o repositório público (passo 6)
- [ ] **Rotacionar os segredos expostos** (nenhum foi copiado para o FastAPI, mas estão no Spring e no compose, e possivelmente no histórico do git):
  - chave do **SendGrid** (gerar nova no painel e revogar a antiga);
  - **`jwt.secret`** do Spring;
  - senha do **Postgres** do compose.
- [ ] Verificar o histórico do git por segredos já commitados (por exemplo com `gitleaks` ou `git log -p | grep`). Se houver, rotacionar mesmo depois de remover do código.
- [ ] Decidir e criar o deploy do FastAPI no **Railway ou Fly.io** (variáveis de ambiente configuradas no painel, `TRUST_PROXY_HEADERS=true` atrás do proxy, `JWT_SECRET` novo e `CORS_ALLOWED_ORIGINS` com o domínio do frontend).
- [ ] Reconectar o MCP do Obsidian **só se voltar a querer usá-lo** (hoje descartado).

### Quando abrir a próxima sessão
- [ ] Abrir uma **sessão nova do Claude Code** para o agente `leandro-fit` carregar de verdade, e testá-lo com uma tarefa pequena. Desde que ele foi criado, os passos rodaram num agente genérico com o mesmo prompt.
- [ ] Aprovar D14 a D18 do passo 5 (ou dizer "pode seguir com as recomendadas").

---

# Passo 1: esqueleto FastAPI ✅

Concluído em 2026-11-22. Escopo: só infraestrutura, nenhuma rota de negócio além de `/health`.

## Decisões aprovadas

| # | Decisão |
|---|---|
| 1 | Pasta `backend-fastapi/` ao lado do Spring (nada do Spring é alterado) |
| 2 | Banco separado `fitai_fastapi` (testes em `fitai_fastapi_test`) no Postgres do compose (porta 5434) |
| 3 | Uma migration inicial consolidada (`0001`), equivalente ao Flyway V1–V8 |
| 4 | Python 3.11 (o instalado na máquina) + venv e pip, porque o `uv` não está instalado |
| 5 | Testes de schema contra o Postgres real do compose |
| 6 | CI (GitHub Actions) fica para o passo 2 |
| 7 | Rotação de segredos expostos é um passo separado |

## O que foi feito

- [x] Postgres do compose no ar, com os bancos `fitai_fastapi` e `fitai_fastapi_test`
- [x] `pyproject.toml`, `.env.example`, `.gitignore`
- [x] `app/core` (config com pydantic-settings, engine async e `get_db`)
- [x] `app/models` (10 tabelas em SQLAlchemy 2.0)
- [x] `app/main.py` com CORS e `app/api/routes/health.py`
- [x] Alembic async e migration `0001_initial_schema`
- [x] Testes: `test_health.py`, `test_schema.py`, `conftest.py` (7 testes passando)
- [x] venv e dependências instalados, `.env` local criado (senha só nele)
- [x] `alembic upgrade head` cria as 10 tabelas e os 5 índices
- [x] `ruff check` e `ruff format` limpos
- [x] uvicorn testado: `/health` responde `{"status":"ok"}` e `/docs` responde 200
- [x] `README.md` (como rodar, como testar, estrutura)

## Ajustes além do plano (feitos pelo agente)

1. `pyproject.toml`: `python-dotenv` em dev, porque o `conftest.py` usa.
2. `tests/conftest.py`: fixture que encerra o engine depois de cada teste. Cada teste roda num event loop próprio, e sem isso 3 testes falhavam com "Event loop is closed". O código de produção não mudou.
3. `pyproject.toml`: ruff com `extend-immutable-calls = ["fastapi.Depends"]` (idioma padrão do FastAPI).
4. `pyproject.toml`: ruff com `known-third-party = ["alembic"]`, porque a pasta `./alembic` confundia a ordenação dos imports.

## Riscos registrados

- `.env.example` usa `CHANGE_ME`. A senha real fica só no `.env`.
- `workout_tags` não tem PK no Spring. O ORM usa PK composta só no mapeamento, e a migration mantém sem PK.
- Timestamps ficam sem timezone, igual ao Spring.

## Schema descoberto no Spring (Flyway V1–V8)

`users`, `workouts`, `workout_tags`, `exercises`, `set_data`, `workout_sessions`, `body_photos`, `workout_generation_jobs`, `body_measurements`, `body_weight_goals`. Banco: PostgreSQL 16.

---

# Passo 2: autenticação + CI 🟡

Status: **implementado em 2026-11-22** (84 testes, ruff limpo); pendente: CI no GitHub e script de contrato contra o Spring (não executados). Base: leitura de `AuthController`, `AuthService`, `JwtUtil`, `JwtFilter`, `RateLimitFilter`, `GoogleTokenVerifier`, `EmailService`, `GlobalExceptionHandler`, `SecurityConfig` e dos DTOs de auth do Spring.

## Resumo

Migrar o módulo `/auth` inteiro (6 rotas) para FastAPI, mantendo o contrato HTTP do Spring. Entram também a dependência `get_current_user` (usada nos passos 3 a 5), o rate limit de `/auth/*` e um workflow de CI para o `backend-fastapi`.

## Contrato a preservar

Todas as rotas são `POST`, públicas, sob `/auth`.

| Rota | Request | Resposta 200 |
|---|---|---|
| `/auth/register` | `{name, email, password}` (name e email não vazios, email válido, senha com 6+ caracteres) | `{token, refreshToken, name, email}` |
| `/auth/login` | `{email, password}` | igual ao register |
| `/auth/google` | `{idToken}` | igual ao register |
| `/auth/refresh` | `{refreshToken}` | igual ao register (novo access e novo refresh) |
| `/auth/forgot-password` | `{email}` | `{"message":"Se o email existir, enviaremos um link de redefinição."}` (sempre, exista ou não) |
| `/auth/reset-password` | `{token, newPassword}` (6+ caracteres) | `{"message":"Senha redefinida com sucesso."}` |

**Erros** (formato `{"error": "..."}`, não o `{"detail": ...}` padrão do FastAPI):

| Situação | Status | Corpo |
|---|---|---|
| Validação do body | 400 | `{"error":"Dados inválidos.","fields":{campo: mensagem}}` |
| JSON malformado | 400 | `{"error":"Corpo da requisição inválido."}` |
| Email já cadastrado | 400 | `{"error":"Email já cadastrado."}` |
| Token de reset inválido ou expirado | 400 | `{"error":"Token inválido."}` / `"Token expirado. Solicite um novo link."` |
| Google inválido | 400 | `{"error":"Token do Google inválido."}` |
| Credenciais, refresh inválido ou Google com email não verificado ou googleId divergente | 401 | `{"error":"Email ou senha incorretos."}` (o Spring usa essa mensagem para todos esses casos) |
| Rate limit | 429 | header `Retry-After: 60`, corpo `{"error":"Muitas tentativas. Aguarde 1 minuto."}` |
| Erro interno | 500 | `{"error":"Erro interno. Tente novamente mais tarde."}` |

Isso exige handlers globais para `RequestValidationError` (FastAPI devolve 422 por padrão, aqui vira 400) e para as exceções de domínio.

## Regras de segurança a reproduzir

- **JWT access token:** HS256, `sub` = email, `iat`, `exp` (padrão 24h, `JWT_EXPIRATION`).
- **Refresh token:** opaco, 48 bytes aleatórios em base64url sem padding, validade de 7 dias. No banco vai só o **hash SHA-256 em hex**; o valor cru só vai na resposta. Há um refresh por usuário, sobrescrito a cada login ou refresh (sem lista de dispositivos).
- **Reset token:** mesma geração e mesmo hash, validade de 30 min. O valor cru vai só no e-mail. Ao resetar: troca a senha, apaga o reset e **invalida o refresh token**.
- **BCrypt:** senhas existentes são BCrypt do Spring (`$2a$`). Uso a lib `bcrypt` direto, sem `passlib` (sem manutenção), e hashes antigos continuam válidos.
- **Timing:** no login, sempre roda o BCrypt, contra um hash descartável quando o email não existe ou a conta é Google-only (evita enumeração de contas). O `forgot-password` envia o e-mail em segundo plano para manter o mesmo tempo de resposta nos dois ramos.
- **Google:** verificar o `idToken` com `google-auth` (audience = `GOOGLE_CLIENT_ID`), exigir `email_verified`, achar usuário por `google_id` ou por email, vincular `google_id` se estiver vazio e recusar se divergir. Conta Google-only (sem senha) não recebe e-mail de reset.
- **Rate limit:** 10 requisições por 60 s por IP em `/auth/*`, janela em memória, com limpeza periódica. `X-Forwarded-For` (último valor da lista) só é usado com `TRUST_PROXY_HEADERS=true`. Middleware próprio em vez de `slowapi`, para reproduzir a mensagem e o `Retry-After`.
- **Concorrência no registro:** capturar `IntegrityError` da constraint única do email e devolver o mesmo 400.

## Arquivos (todos em `backend-fastapi/`)

```
app/core/security.py          # BCrypt, JWT, refresh token opaco, hash SHA-256
app/core/config.py            # + jwt_secret, jwt_expiration, jwt_refresh_expiration, google_client_id,
                              #   sendgrid_api_key, sendgrid_from, frontend_url, trust_proxy_headers
app/core/exceptions.py        # AppError (400), UnauthorizedError (401), TooManyRequests (429)
app/core/error_handlers.py    # handlers globais no formato {"error": ...}
app/core/rate_limit.py        # middleware de rate limit para /auth/*
app/schemas/auth.py           # Pydantic v2: Register/Login/Google/Refresh/Forgot/Reset + AuthResponse
app/repositories/user.py      # get_by_email, get_by_google_id, get_by_refresh_hash, get_by_reset_hash
app/services/auth.py          # regras do AuthService
app/services/google.py        # verificação do idToken (isolada para mock nos testes)
app/services/email.py         # SendGrid via httpx (assíncrono)
app/messaging/audit.py        # AuditPublisher: interface + implementação que só loga (D3)
app/api/routes/auth.py        # as 6 rotas, tags e exemplos OpenAPI
app/api/deps.py               # get_current_user (Bearer JWT -> User)
app/main.py                   # registra router, handlers e middleware
.env.example                  # + novas variáveis (placeholders)
tests/test_auth_*.py
.github/workflows/backend-fastapi.yml
```

Dependências novas: `bcrypt`, `PyJWT`, `google-auth`, `email-validator`. Spring, frontend, worker e compose não são alterados.

## Passos

1. [x] Config e `core/security.py`, com testes unitários (hash, JWT, expiração, refresh).
2. [x] Exceções e handlers globais, com teste do formato `{"error"}` e do 400 de validação.
3. [x] Repositório de usuário e `register`/`login`, com testes de integração no Postgres real.
4. [x] `refresh` e `get_current_user`.
5. [x] `forgot-password` e `reset-password` (com `BackgroundTasks` e e-mail mockado).
6. [x] `google` (verificador mockado).
7. [x] Middleware de rate limit.
8. [x] Revisão: `ruff`, `pytest`, conferir o `/docs` e atualizar o README.
9. [x] Workflow de CI.
10. [x] Script de teste de contrato contra o Spring (D5).

## Testes

- **Unitários:** BCrypt (inclusive um hash `$2a$` gerado pelo Spring), JWT (válido, expirado, assinatura errada), hash SHA-256.
- **Integração (`httpx.AsyncClient` + Postgres de teste):** cada rota nos caminhos feliz e de erro do contrato. Casos específicos: registro duplicado, login com email inexistente (mesmo erro de senha errada), refresh expirado limpa o token, reset invalida o refresh, Google com email não verificado, Google com `google_id` divergente, 11ª requisição em 60 s dá 429.
- **Dependência:** `get_current_user` com token válido, ausente, malformado, expirado e de usuário apagado.

## CI

Workflow separado, só dispara com mudanças em `backend-fastapi/**`. O `.github/workflows/ci.yml` existente não é alterado.
- Serviço Postgres 16, Python 3.11.
- `pip install -e ".[dev]"`, `ruff check`, `ruff format --check`, `alembic upgrade head`, `pytest`.
- Segredos de teste ficam como variáveis fixas no workflow, sem valores reais.

## Decisões (D1 a D6 aprovadas em 2026-11-22, todas conforme a recomendação)

| # | Pergunta | Aprovado |
|---|---|---|
| D1 ✅ | **401 ou 403 em rota protegida sem token válido.** O frontend ([lib/api.ts](../frontend/lib/api.ts)) só tenta o refresh com 401. O Spring, sem `AuthenticationEntryPoint` configurado, tende a devolver 403 (não testei). | **401**, que é o correto e o que o frontend espera. Muda em relação ao Spring, mas não quebra o frontend. |
| D2 ✅ | **Segredo do JWT.** Usar o mesmo do Spring mantém tokens válidos entre os backends, mas exige compartilhar o segredo. | Segredo **novo**, só no `.env`. Quem trocar de backend faz login de novo (os bancos são separados). |
| D3 ✅ | **Auditoria Kafka** (`user.registered`, `user.login`). | Só interface que loga. O producer real (`aiokafka`) entra no passo 5. |
| D4 ✅ | **E-mail de reset.** | SendGrid via `httpx`; em dev (sem `SENDGRID_API_KEY`) só loga o link. |
| D5 ✅ | **Teste de contrato contra o Spring.** | Script em `backend-fastapi/scripts/`, fora da CI (exige o Spring rodando). |
| D6 ✅ | **Senhas com mais de 72 bytes** (BCrypt ignora o excedente). | Rejeitar com 400 (máximo de 72 bytes). Restrição nova em relação ao Spring. |

## O que foi feito no passo 2

- 6 rotas em `app/api/routes/auth.py`; serviço, repositório, schemas, `core/security`, `exceptions`, `error_handlers`, `rate_limit`, `services/google` e `services/email`, `messaging/audit`, `api/deps.py`
- 84 testes (unitários e de integração no Postgres de teste, Google e SendGrid mockados); `tests/conftest.py` zera `users` e o rate limiter entre testes
- `.github/workflows/backend-fastapi.yml` (ruff, alembic, pytest, Postgres 16, Python 3.11), sem tocar no `ci.yml`
- `scripts/contract_test.py` (D5)
- README com rotas e variáveis

## Desvios e ajustes em relação ao plano

1. `TRUST_PROXY_HEADERS` tem padrão `false` (o Spring usa `true`): mais seguro; em produção atrás de proxy, ligar explicitamente.
2. `alembic/env.py`: `fileConfig(..., disable_existing_loggers=False)`. Sem isso, o alembic (rodando dentro da suíte) desabilitava loggers já criados, como o de auditoria.
3. `httpx`, `requests` (transporte do `google-auth`) passaram a dependências de runtime; `httpx` saiu do grupo dev.
4. Login com senha de mais de 72 bytes devolve 401 (não confere o hash), e não 400; o limite de 72 bytes com 400 vale em register e reset (D6).
5. Google: sem `GOOGLE_CLIENT_ID` o login é recusado (o `google-auth` pularia a checagem de audience); sem `name` no token usa a parte local do e-mail (o Spring estouraria 500). Corrida na criação da conta Google devolve 400 "Dados inválidos.".
6. `get_current_user` responde 401 com `{"error":"Não autenticado."}` (sem token) ou `"Token inválido ou expirado."`.
7. Em dev (sem `SENDGRID_API_KEY`) o log traz o link de reset com o token cru, conforme D4.
8. Ainda não existe rota protegida real; `get_current_user` foi testado com uma rota temporária.

## Riscos

- **Formato de erro:** o frontend lê `error` e `fields`. Se algum handler escapar, mostra mensagem errada. Os testes de contrato cobrem. o frontend lê `error` e `fields`. Se algum handler escapar, mostra mensagem errada. Os testes de contrato cobrem.
- **Rate limit em memória:** vale por processo; com mais de um worker o limite se multiplica. Igual ao Spring, vai documentado. Redis fica como evolução.
- **`google-auth` faz chamada de rede** para baixar as chaves públicas do Google. Nos testes fica mockado.
- **Usuários do Spring não existem no FastAPI** (bancos separados) até haver migração de dados, fora do escopo.

## Critérios de pronto

- [x] As 6 rotas respondem como o contrato (verificado por testes; contra o Spring real, não)
- [x] `get_current_user` pronto para os próximos passos
- [x] `pytest` verde e `ruff` limpo
- [ ] CI verde no GitHub (workflow criado e o YAML parseia, mas não foi executado no GitHub)
- [x] Nenhum segredo no código
- [x] Spring e frontend intocados

---

# Passo 3: workouts e sessions 🟡

Status: **implementado em 2026-11-22** (136 testes, ruff limpo); pendente: script de contrato contra o Spring (não executado). D7 a D10 aprovadas. Base: leitura de `WorkoutController`, `WorkoutService` (partes de CRUD e sessão), `WorkoutRepository`, `WorkoutSessionRepository`, das entidades e dos DTOs de treino e sessão do Spring.

## Resumo

Migrar o CRUD de treinos e o registro de sessões, mantendo o contrato do Spring. Todas as rotas exigem `get_current_user` e só enxergam os treinos do próprio usuário. `GET /workouts/progress` e o streak ficam no passo 4.

## Contrato a preservar

| Rota | Request | Resposta |
|---|---|---|
| `GET /workouts` | , | 200, lista de `WorkoutDto` do usuário |
| `GET /workouts/{id}` | , | 200 `WorkoutDto` |
| `POST /workouts` | `WorkoutRequest` | 200 `WorkoutDto` (o Spring devolve 200, não 201) |
| `PUT /workouts/{id}` | `WorkoutRequest` | 200 `WorkoutDto` |
| `DELETE /workouts/{id}` | , | **204** sem corpo |
| `POST /workouts/{id}/session` | `SessionRequest` | 200 `{setsCompleted, totalVolume, durationMinutes}` |
| `GET /workouts/sessions/recent?days=30` | `days` entre 1 e 3650 | 200, lista de `SessionHistoryDto` (mais recentes primeiro) |

*A rota `DELETE` não estava na lista do resumo anterior; o Spring a tem.*

**Formatos (JSON em camelCase):**
- `WorkoutRequest`: `name` (obrigatório), `code` (obrigatório, até 2 caracteres), `schedule`, `tags[]`, `exercises[]`.
- `ExerciseDto`: `id`, `name` (obrigatório), `muscle`, `restSeconds`, `sets[]`.
- `SetDataDto`: `id`, `reps` (≥ 0), `weight` (≥ 0), `done`, `prev`.
- `WorkoutDto` (resposta): os campos acima mais `duration` (= `totalSets × 3`), `totalSets`, `volume` (soma de peso × reps de todas as séries, 1 casa decimal) e `lastDone`. Valores nulos aparecem no JSON como `null`, como no Spring.
- `SessionRequest`: `durationMinutes`, `notes` (aceito e **ignorado**, o Spring também não o grava), `exercises[]` (obrigatório) com `{exerciseId, sets[{setIndex, weight, reps, done}]}`.
- `SessionHistoryDto`: `workoutId`, `workoutName`, `workoutCode`, `executedAt`, `durationMinutes`, `setsCompleted`, `totalVolume`.

**Erros:** os mesmos handlers do passo 2.
- Treino inexistente **ou de outro usuário**: 404 `{"error":"Treino não encontrado."}` (não vaza a existência).
- Validação do body: 400 `{"error":"Dados inválidos.","fields":{...}}`.
- Sem token válido: 401 (D1 do passo 2).

## Regras de negócio a reproduzir

- **Ordem preservada:** exercícios e séries têm coluna `position` (0-based). Na criação e na atualização, gravo a posição pelo índice na lista.
- **`done` nulo vira `false`** ao criar e atualizar.
- **`PUT` substitui tudo:** apaga todos os exercícios e séries antigos e recria. Os **ids dos exercícios e das séries mudam**. Preservo isso, mas registro no README como particularidade.
- **`POST /{id}/session`**, numa única transação:
  - Para cada série enviada: `prev` recebe o `weight` anterior (mesmo se a requisição não trouxer peso), `weight` e `reps` só mudam se vierem preenchidos, `done` vira `true` só se vier `true`.
  - `exerciseId` que não pertence ao treino, `setIndex` nulo e `setIndex` fora do intervalo são **ignorados em silêncio**.
  - `setsCompleted` conta as séries com `done`, e `totalVolume` soma peso × reps só dessas séries (usando o peso e as reps já atualizados), arredondado a 1 casa.
  - Grava uma linha em `WorkoutSession` (`durationMinutes` vira 0 se não vier) e devolve o resumo.
- **`GET /sessions/recent`:** sessões do usuário com `executedAt` depois de `agora - days`, da mais recente para a mais antiga.
- **Eventos de auditoria** (pelo `AuditPublisher` do passo 2): `workout.created`, `workout.deleted`, `workout.session_completed`.
- **`lastDone`:** o Spring **nunca o preenche** (sempre `null`), embora o frontend o leia em `treinos/page.tsx` para mostrar "último treino há X". Mantenho `null` para preservar o contrato (D8).

## Arquivos (todos em `backend-fastapi/`)

```
app/schemas/workout.py        # Pydantic v2 em camelCase: WorkoutRequest/Dto, ExerciseDto, SetDataDto,
                              #   SessionRequest/Response, SessionHistoryDto
app/repositories/workout.py   # listar/buscar por (id, usuário), com selectinload de tags, exercícios e séries
app/repositories/session.py   # sessões recentes por usuário e data
app/services/workout.py       # CRUD, saveSession, toDto (campos calculados)
app/api/routes/workouts.py    # as 7 rotas; /sessions/recent registrada ANTES de /{id}
app/main.py                   # registra o router
scripts/contract_test.py      # + cenários de treinos e sessões
tests/test_workouts_*.py
```

Sem migration nova: o schema já existe. O Spring, o frontend, o worker e o compose não são alterados.

## Passos

1. [x] Schemas Pydantic (camelCase, validações, `Query(ge=1, le=3650)`) e função de montagem do `WorkoutDto` com testes unitários dos cálculos (`totalSets`, `volume`, `duration`).
2. [x] Repositórios e `GET /workouts`, `GET /workouts/{id}` (isolamento entre usuários).
3. [x] `POST /workouts` e `PUT /workouts/{id}` (posições, substituição total).
4. [x] `DELETE /workouts/{id}` (cascata em exercícios, séries, tags e sessões).
5. [x] `POST /workouts/{id}/session`.
6. [x] `GET /workouts/sessions/recent`.
7. [x] Eventos de auditoria, `ruff`, `pytest`, conferir `/docs` e atualizar README e este plano.
8. [x] Estender o script de contrato com os cenários de treinos.

## Testes (Postgres real, usuários criados via `/auth/register`)

- **Isolamento:** o usuário B recebe 404 em GET, PUT, DELETE e session de um treino do usuário A, e `GET /workouts` só lista os próprios.
- **CRUD:** criação com ordem de exercícios e séries preservada; `done` nulo vira `false`; `PUT` troca os exercícios; `DELETE` devolve 204 e remove tudo em cascata.
- **Sessão:** soma de volume e arredondamento, `prev` recebendo o peso anterior, série não feita sem volume, `exerciseId` e `setIndex` inválidos ignorados, `durationMinutes` ausente vira 0, linha criada em `workout_sessions`.
- **Recentes:** filtro por `days`, ordem decrescente, `days=0` e `days=3651` dão 400.
- **Validação e autenticação:** nome vazio, `code` com 3 caracteres, `reps` negativo (400 com `fields`) e rotas sem token (401).

## Decisões (D7 a D10 aprovadas em 2026-11-22, todas conforme a recomendação)

| # | Pergunta | Aprovado |
|---|---|---|
| D7 ✅ | **Fuso de `executedAt`.** O Spring grava `LocalDateTime.now()` (hora local do servidor, sem fuso). O streak do passo 4 usa o dia dessa data. | Gravar em **UTC** (datetime sem fuso) e documentar. Evita o streak mudar de dia conforme o servidor, mas pode divergir do Spring em até algumas horas. |
| D8 ✅ | **`lastDone`** sempre nulo no Spring. | Manter `null` agora. Calcular a partir da última sessão é uma melhoria barata, mas muda o contrato; entra como sugestão para depois. |
| D9 ✅ | **`exerciseId` ou `setIndex` inválido na sessão.** O Spring ignora. | Manter o comportamento (ignorar e logar em `warning`), para não quebrar o frontend. |
| D10 ✅ | **`days` fora de 1–3650.** O Spring devolve `{"error":"Dados inválidos."}` sem `fields`; o handler global do passo 2 incluiria `fields`. | Aceitar a diferença: o corpo extra não afeta o frontend. Registrar como desvio. |

## Riscos

- **Lazy loading no SQLAlchemy async:** acessar `exercises` ou `sets` sem carregar antes dá `MissingGreenlet`. Mitigação: `selectinload` nos repositórios e testes cobrindo cada rota.
- **`PUT` recria os ids:** qualquer tela que guarde o id de um exercício entre edições perde a referência. É o comportamento atual do Spring.
- **Concorrência:** duas sessões simultâneas no mesmo treino disputam `prev` e `weight`. O Spring tem o mesmo problema; documento, sem tratar.
- **Contrato do `WorkoutDto`:** campos nulos precisam aparecer como `null` no JSON, não sumir. Teste explícito.
- **Contra o Spring real:** o script de contrato só valida depois de rodar com os dois backends no ar.

## O que foi feito no passo 3

- 7 rotas em `app/api/routes/workouts.py` (`/sessions/recent` registrada antes de `/{id}`); `schemas/workout.py`, `repositories/workout.py` (workout e sessão, com `selectinload`), `services/workout.py` (CRUD, `save_session`, `to_dto`)
- `NotFoundError` (404) em `core/exceptions.py`; `get_current_user` e `AuditPublisher` reaproveitados
- Auditoria: `workout.created`, `workout.deleted` e `workout.session_completed`, publicados depois do commit
- 52 testes novos (136 no total): unitários dos cálculos, CRUD, isolamento, validação, sessão, recentes, auditoria. Fixture `make_user` no `conftest.py`
- `scripts/contract_test.py` com 22 cenários de treinos/sessões. Só rodei esses cenários contra o FastAPI (smoke, banco de teste) para checar o script; **não foi executado contra o Spring**
- README com as rotas e a particularidade do `PUT`. Sem migration nova.

## Desvios e ajustes em relação ao plano

1. `core/error_handlers.py`: o nome do campo agora também tira o prefixo `query`/`path` (antes só `body`), para o 400 de `days` sair com `fields: {"days": ...}` (D10) em vez de `query.days`.
2. Nomes de campos aninhados em `fields` usam ponto (`exercises.0.name`); o Spring usa colchetes (`exercises[0].name`). Vale também para o passo 2; o frontend só exibe a mensagem.
3. Tags duplicadas na requisição são deduplicadas (a PK composta do ORM não admite repetição); o Spring guardaria as duas.
4. Limite de 255 caracteres em `name`, `muscle`, `schedule` e cada tag (400); no Spring estouraria o banco (500).
5. Id de rota maior que int64 e id não numérico respondem 400 de validação (evita 500 do Postgres).
6. Tags são lidas sem coluna de ordem (o schema do Spring não tem); a ordem de leitura depende do Postgres e, na prática, é a de inserção.
7. `PUT` preserva as linhas de tag que continuam na lista e apaga/insere só a diferença.
8. Auditoria é publicada após o commit (o Spring publica dentro da transação).
9. Não verificado: formato exato de `executedAt` do Spring (Jackson); o FastAPI devolve ISO sem fuso (`2026-11-22T12:00:00.123456`).
10. (Revisado no passo 4, D12) `round1` do passo 3 já reproduzia o `Math.round` do Java; passou a morar em `app/core/numbers.py`, sem mudança de comportamento.

## Critérios de pronto

- [x] As 7 rotas respondem como o contrato (verificado por testes; contra o Spring real, não)
- [x] Isolamento entre usuários coberto por testes
- [x] `pytest` verde e `ruff` limpo
- [ ] Script de contrato estendido (estendido, mas ainda não executado contra o Spring)
- [x] Nenhum segredo no código
- [x] Spring e frontend intocados

---

# Passo 4: progress, streak, medidas, fotos e metas 🟡

Status: **implementado em 2026-11-22** (258 testes, ruff limpo); pendente: script de contrato contra o Spring (não executado). D11 a D13 aprovadas nas recomendadas. Base: leitura de `WorkoutService.getProgress`, `computeSuggestion`, `parseScheduledDays`, `computeCurrentStreak`, dos três controllers e serviços de corpo (`BodyMeasurement`, `BodyPhoto`, `BodyWeightGoal`) e dos DTOs de request e response.

## Resumo

Migrar `GET /workouts/progress` (com streak e sugestão de carga) e os três CRUDs de evolução física, mantendo o contrato do Spring. Esse é o passo com mais **regras de negócio** do projeto: o cálculo de progresso, o streak e a derivação de "meta atingida". Todas as rotas exigem `get_current_user` e isolam os dados por usuário.

## Contrato a preservar

| Rota | Request | Resposta |
|---|---|---|
| `GET /workouts/progress` | , | 200 `ProgressDto` |
| `POST /body-measurements` | `BodyMeasurementRequest` | **201** `BodyMeasurementDto` |
| `GET /body-measurements` | , | 200, lista por `measuredAt` decrescente |
| `DELETE /body-measurements/{id}` | , | 204 (404 `"Medida não encontrada."`) |
| `POST /body-photos` | `BodyPhotoRequest` | **201** `BodyPhotoDto` |
| `GET /body-photos?muscleGroup=` | filtro opcional | 200, lista por `capturedAt` decrescente |
| `DELETE /body-photos/{id}` | , | 204 (404 `"Foto não encontrada."`) |
| `POST /body-weight-goals` | `BodyWeightGoalRequest` | **201** `BodyWeightGoalDto` |
| `GET /body-weight-goals` | , | 200, lista por `createdAt` decrescente |
| `DELETE /body-weight-goals/{id}` | , | 204 (404 `"Meta não encontrada."`) |

Regra comum: "não existe" e "é de outro usuário" são indistinguíveis, sempre **404**, nunca 403.

**Validações (400 com `fields`, pelos handlers do passo 2):**
- Medida: `weightKg` obrigatório, de 20 a 500; `heightCm` opcional, de 50 a 260; `bodyFatPct` opcional, de 1 a 70; `measuredAt` obrigatório e não pode ser futuro; `note` até 280 caracteres, com trim, e vazio vira `null`.
- Foto: `muscleGroup` obrigatório, até 50 caracteres, com trim; `photoUrl` obrigatório, até 2048, só `https://...`; `capturedAt` obrigatório e não pode ser futuro.
- Meta: `targetWeightKg` obrigatório, de 20 a 500; `targetDate` opcional, e se vier não pode estar no passado.

**Formatos de resposta (camelCase, nulos presentes como `null`):**
- `BodyMeasurementDto`: `id`, `measuredAt`, `weightKg`, `heightCm`, `bodyFatPct`, `note`.
- `BodyPhotoDto`: `id`, `muscleGroup`, `photoUrl`, `capturedAt`.
- `BodyWeightGoalDto`: `id`, `targetWeightKg`, `targetDate`, `createdAt` (instante em ISO com `Z`) mais os **derivados** `startWeightKg`, `currentWeightKg`, `direction` (`"cut"`, `"bulk"` ou `null`), `achieved` (booleano) e `achievedOn`.
- `ProgressDto`: `totalVolume`, `totalSetsCompleted`, `totalWorkouts`, `volumePerWorkout[]`, `workoutLabels[]`, `exercises[]` (`{name, muscle, currentWeight, prevWeight, delta, totalSets, volume, suggestion}`) e `currentStreak`.

## Regras de negócio a reproduzir

**Progress (`GET /workouts/progress`)**
- `totalVolume` e `totalSetsCompleted` vêm **somando `WorkoutSession`**, nunca `SetData` (regra do `ARCHITECTURE.md`; já foi um bug no Spring). `volume` nulo conta como 0.
- `volumePerWorkout` e `workoutLabels` são **por treino**, calculados a partir das séries com `done = true` (peso × reps). É um conceito diferente do total global e não deve ser misturado com ele.
- Por exercício: `currentWeight` e `prevWeight` são o **maior** peso atual e o maior `prev` entre as séries; `delta = current - prev`, com 1 casa; `volume` soma só as séries feitas; `totalSets` conta todas as séries cadastradas.
- Exercícios de mesmo nome (sem diferenciar maiúsculas) entre treinos viram **uma entrada só**, e a existente só é trocada quando o novo `currentWeight` é **estritamente maior**.
- Lista de exercícios ordenada por `delta` decrescente (ordenação estável).
- `suggestion`: `null` se `maxPrev <= 0`; `"subir_carga"` se todas as séries foram feitas e `|current - prev| < 0.01`; `"manter_carga"` se alguma série não foi feita; senão `null`. Nunca sugere redução.

**Streak (`currentStreak`)**
- Dias agendados vêm do texto livre `schedule` dos treinos, separado por `,`, `·` ou espaços. Abreviações: `seg, ter, qua, qui, sex, sab, dom` (minúsculas, com `á` trocado por `a`). Token desconhecido é ignorado com `warning`.
- Sem nenhum dia agendado, o streak é 0.
- Anda de hoje para trás (limite de 3650 dias): dia **não agendado** é pulado sem contar nem quebrar; dia agendado com sessão soma 1; **hoje** agendado e ainda sem sessão não quebra; dia agendado no passado sem sessão **quebra**.
- Usa **todo o histórico** de sessões, sem janela de datas.

**Meta de peso (`BodyWeightGoalDto`)**: derivada na leitura, **nunca gravada** (Regra da Honestidade do Painel, `DESIGN.md`). Função pura, sem I/O.
- Sem medidas: só os campos crus, com derivados `null` e `achieved = false`.
- `baseline` = peso da medida mais recente com data ≤ data de criação da meta; se não houver, a primeira medida de todas.
- Alvo == baseline: atingida, sem `direction`; `achievedOn` é a primeira medida com peso exatamente igual ao alvo (ou a data do baseline).
- Alvo < baseline: `"cut"`, atingida na primeira medida com peso ≤ alvo. Alvo > baseline: `"bulk"`, atingida na primeira com peso ≥ alvo. `achievedOn` é a data dessa medida.
- `currentWeightKg` é o peso da medida mais recente.

**Fotos:** o filtro `muscleGroup` ignora maiúsculas e minúsculas; vazio ou em branco significa sem filtro. O upload da imagem acontece no frontend (storage externo); o backend só guarda a URL.

## Arquivos (todos em `backend-fastapi/`)

```
app/schemas/progress.py       # ProgressDto, ExerciseProgressDto
app/schemas/body.py           # Request/Dto de medidas, fotos e metas (camelCase, faixas de validação)
app/repositories/body.py      # medidas, fotos e metas por usuário, sempre filtrando na query
app/services/progress.py      # getProgress, computeSuggestion, parseScheduledDays, computeCurrentStreak
app/services/body.py          # CRUDs e evaluate() da meta (função pura)
app/api/routes/workouts.py    # + GET /workouts/progress, registrada ANTES de /{id}
app/api/routes/body.py        # /body-measurements, /body-photos, /body-weight-goals
app/main.py                   # registra os routers
scripts/contract_test.py      # + cenários do passo 4
tests/test_progress_*.py, tests/test_body_*.py
```

Sem migration nova: as tabelas já existem. Spring, frontend, worker e compose não são alterados.

## Passos

1. [x] Schemas de corpo e de progresso, com testes de validação nos limites das faixas.
2. [x] `evaluate()` da meta como função pura, com testes unitários (sem medidas, cut, bulk, alvo igual, baseline antes e depois da criação, `achievedOn`).
3. [x] CRUDs de medidas, fotos e metas, com isolamento entre usuários.
4. [x] `computeSuggestion` e `parseScheduledDays` com testes unitários (inclui `"Seg · Qui"`, `"Sáb"` e token inválido).
5. [x] `computeCurrentStreak` com **relógio injetável**, para testar hoje, ontem e lacunas sem depender da data real.
6. [x] `GET /workouts/progress` integrando tudo, com testes de integração.
7. [x] `ruff`, `pytest`, conferir `/docs`, atualizar README e este plano.
8. [x] Estender o script de contrato com os cenários do passo 4.

## Testes

- **Progress:** um treino executado 3 vezes soma as 3 sessões em `totalVolume` (a regressão que o `ARCHITECTURE.md` descreve); exercícios duplicados por nome; ordenação por `delta`; `suggestion` nos três casos; usuário sem treinos devolve zeros e listas vazias.
- **Streak:** sequência contínua, dia agendado perdido quebra, hoje sem sessão não quebra, dias fora do schedule são pulados, `schedule` vazio dá 0, sessões antigas além de 90 dias contam.
- **Metas:** os cenários da seção de regras, mais "apagar a medida que atingiu a meta desfaz o `achieved`" (prova que é derivado).
- **CRUDs:** 201 e 204, ordenação, isolamento (usuário B recebe 404), filtro de foto sem diferenciar maiúsculas, rejeição de URL `http://`, `measuredAt` futuro, `note` com trim e vazio virando `null`, limites de peso, altura e gordura.

## Decisões (D11 a D13 aprovadas em 2026-11-22, todas conforme a recomendação)

| # | Pergunta | Aprovado |
|---|---|---|
| D11 ✅ | **Fuso do "hoje"** (streak, `PastOrPresent` de datas, `createdAt` da meta). O Spring usa a hora do servidor. | **UTC**, coerente com o D7 do passo 3. Para quem treina à noite no Brasil (UTC-3), uma sessão depois das 21h cai no dia seguinte e pode distorcer o streak. Já acontece no Spring se o servidor roda em UTC. Registro como limitação; a correção real é o frontend enviar o fuso, fora de escopo. |
| D12 ✅ | **Arredondamento a 1 casa.** O `Math.round` do Java arredonda 0,5 para cima; o `round()` do Python arredonda para o par mais próximo (banker's), então 2,25 daria 2,2 em vez de 2,3. | **Reproduzir o do Java** (`floor(x * 10 + 0.5) / 10`) numa função única reutilizada em toda a API. Vale checar se o passo 3 usou `round()`. |
| D13 ✅ | **Ordem de `volumePerWorkout`.** O Spring não usa `ORDER BY` (na prática vem por id). | Ordenar por **id crescente**, para ser determinístico e igual ao que se observa hoje. |

## Riscos

- **Divergência numérica:** pontos flutuantes e arredondamento são o ponto mais frágil do contrato. Mitigo com a função única de arredondamento (D12) e testes com valores nos limites (x,x5).
- **Comparação exata em float** (`target == baseline` e `weight == target`): reproduzo igual ao Spring, mas é frágil. Registro como observação.
- **Streak depende do relógio e do fuso:** resolvido com relógio injetável (`get_clock`); o fuso (UTC) segue como limitação documentada (D11).
- **Rota `/progress` vs `/{id}`:** se for registrada depois de `/{id}`, o FastAPI tenta converter `"progress"` em inteiro e devolve 400. Teste explícito.
- **Dados de outro usuário:** toda consulta filtra por usuário na própria query, nunca em memória.
- **Contra o Spring real:** o script de contrato só valida depois de rodar com os dois backends no ar.

## O que foi feito no passo 4

- 10 rotas: `GET /workouts/progress` (registrada antes de `/{id}`) e os CRUDs de `/body-measurements`, `/body-photos` e `/body-weight-goals` (201 no POST, 204 no DELETE, 404 indistinguível para dado de outro usuário)
- `app/core/numbers.py` (`round1`, função única do D12) e `app/core/clock.py` + `get_clock` em `api/deps.py` (relógio injetável, UTC, D11)
- `schemas/body.py`, `schemas/progress.py`, `repositories/body.py` (filtro por usuário sempre na query; `list_for_progress` em `repositories/workout.py`), `services/body.py` (CRUDs e `evaluate()` pura da meta), `services/progress.py` (`build_progress`, `compute_suggestion`, `parse_scheduled_days`, `compute_current_streak`, todos puros), `api/routes/body.py`
- 122 testes novos (258 no total): `test_numbers`, `test_body_unit` (faixas, `evaluate`), `test_body_crud` (CRUDs, isolamento, meta derivada, "apagar a medida desfaz o `achieved`"), `test_progress_unit` (sugestão, schedule, streak, agregação), `test_progress_api` (regressão das 3 sessões somando 1800, ordem por id, streak com relógio fixo e histórico além de 90 dias, isolamento, rota `/progress` não engolida por `/{id}`)
- `scripts/contract_test.py` com cerca de 45 cenários novos (progress, medidas, metas, fotos). Rodei os cenários só contra o FastAPI (smoke no banco de teste) para validar o script; **não foi executado contra o Spring** (o Spring não foi subido)
- README com as rotas novas, regras do streak e do fuso. Sem migration nova.
- O rascunho `plano-passo-4.md` já está mesclado aqui e ficou redundante; não foi apagado (decisão do Leandro).

## Desvios e ajustes em relação ao plano

1. **Arredondamento (D12):** a função do passo 3 já era half-up como o Java (`floor(x * 10 + 0.5) / 10`), então não havia bug de `round()`. Só foi movida de `services/workout.py` para `core/numbers.py` e reutilizada em progress; o teste migrou para `tests/test_numbers.py`, parametrizado (0,25 dá 0,3; 2,25 dá 2,3; negativos como o `Math.round`).
2. `math.fsum` nos totais de sessão (aproxima o `DoubleStream.sum` do Java, que usa soma compensada); soma simples nos volumes por treino e por exercício, como no Java. Diferenças de 1 ulp só importariam em valores exatamente na fronteira do arredondamento.
3. Chave do nome do exercício usa `str.lower()` (o Spring usa `toLowerCase(Locale.ROOT)`); pode divergir em caracteres Unicode raros. O parser de `schedule` usa separadores e `trim` ASCII para igualar o `split` e o `trim` do Java.
4. As validações de data (`PastOrPresent`, `FutureOrPresent`) usam `today_utc()` e não o relógio injetável; os testes usam a data real. Só o streak e o `createdAt` da meta usam o relógio injetado.
5. Data em formato inválido (ex.: `"2026-13-40"`) responde 400 com `fields`; o Spring provavelmente devolveria `"Corpo da requisição inválido."` (não verificado).
6. Listas ganham desempate por `id` decrescente (medidas, fotos, metas); o Spring não tem desempate. O `measurementsAsc` da meta é o inverso dessa lista.
7. `createdAt` da meta sai como `isoformat() + "Z"` (microssegundos quando não nulos). O `Instant` do Java imprime 3, 6 ou 9 casas; o formato exato do Spring não foi verificado. Vem do relógio injetado, não do default do banco.
8. Uma medida do mesmo dia da criação da meta conta como baseline (`measuredAt <= data de criação`), igual ao Spring; criar uma medida de hoje depois da meta pode mudar `startWeightKg` e a `direction` (observação, não bug novo).
9. Sem eventos de auditoria nos CRUDs de corpo (o Spring também não publica nenhum).
10. Comparação exata de float em `target == baseline` e `peso == alvo` reproduzida do Spring (frágil, já registrada nos riscos).
11. Os totais de `/progress` e o dia do streak usam `executed_at` em UTC (D7 e D11); perto da meia-noite o resultado pode divergir do Spring, que usa o fuso do servidor.

## Critérios de pronto (passo 4)

- [x] As 10 rotas respondem como o contrato (verificado por testes; contra o Spring real, não)
- [x] `/workouts/progress` soma `WorkoutSession` (teste de regressão)
- [x] Streak e meta cobertos por testes unitários e de integração
- [x] Isolamento entre usuários coberto por testes
- [x] `pytest` verde e `ruff` limpo
- [ ] Script de contrato estendido (estendido, mas ainda não executado contra o Spring)
- [x] Nenhum segredo no código
- [x] Spring e frontend intocados

---

# Passo 5: geração de treino por IA + Kafka 📝 (planejado para 2026-11-23)

Status: **plano pronto, aguardando aprovação das decisões D14 a D18**. Base: leitura de `WorkoutGenerationController`, `WorkoutGenerationService`, `WorkoutGenerationEventPublisher`, `WorkoutGenerationResultListener`, `KafkaListenerConfig`, `AuditEventPublisher`, dos eventos e DTOs, e do worker Node (`worker/src/*`).

## Antes de começar (5 minutos)

- [ ] `docker compose up -d postgres redpanda` e conferir que os dois sobem (o Redpanda roda em `--mode dev-container`, que cria tópicos automaticamente).
- [ ] Rodar `pytest` uma vez e anotar o tempo. A suíte levou **8 minutos** no passo 4, contra ~50 s no passo 3. Se continuar lenta, investigar antes de somar mais testes.
- [ ] Atualizar o [leandro-fit.md](../.claude/agents/leandro-fit.md): ainda diz "84 testes" e trata o passo 3 como pendente.
- [ ] Decidir se apaga o `plano-passo-2.md`, que é redundante.

## Resumo

Migrar a geração assíncrona de treino: o backend recebe o pedido, cria um job `PENDING`, publica no Kafka, e um **worker Node (que não muda)** chama a Groq e devolve o resultado por outro tópico. O FastAPI passa a ser um substituto do Spring nessa conversa: **mesmos tópicos, mesmos JSONs, mesmo grupo de consumo**. Entram também o **producer real de auditoria** (hoje só loga, D3 do passo 2) e o consumer do resultado.

```
Frontend --POST--> FastAPI --(salva PENDING)--> Postgres
                      |
                      +--publica--> fitai.workout-generation-requested --> Worker Node --> Groq
                                                                              |
Frontend --GET /{id} (polling)--> FastAPI <--consome-- fitai.workout-generation-result <---+
```

## Contrato HTTP a preservar

| Rota | Request | Resposta |
|---|---|---|
| `POST /workout-generation-jobs` | `WorkoutGenerationRequest` | **202** `WorkoutGenerationJobDto` |
| `GET /workout-generation-jobs/{id}` | , | 200 `WorkoutGenerationJobDto` |

- `WorkoutGenerationJobDto`: `{id, status, workouts, errorMessage}`. `status` é `PENDING`, `PROCESSING` (existe no enum, hoje não é usado), `DONE` ou `FAILED`. `workouts` só vem preenchido em `DONE` (lista no formato de `WorkoutRequest` do passo 3) e `errorMessage` só em `FAILED`; fora disso são `null`.
- `WorkoutGenerationRequest`, com lista fechada de valores (defesa contra injeção de texto no prompt da Groq). A validação precisa casar o **texto inteiro**, como o `@Pattern` do Java:
  - `level`: `Iniciante`, `Intermediário` ou `Avançado` (erro `"Nível inválido."`)
  - `goal`: `Hipertrofia`, `Força`, `Resistência` ou `Emagrecimento` (`"Objetivo inválido."`)
  - `days`: `3 dias` a `6 dias` (`"Dias inválidos."`)
  - `equipment`: `Academia completa`, `Halteres + barra` ou `Apenas peso corporal` (`"Equipamento inválido."`)
  - `duration`: `30 min`, `45 min`, `60 min` ou `90 min` (`"Duração inválida."`)
  - todos obrigatórios; o 400 sai com `fields` pelos handlers existentes.
- **Erros:** job inexistente ou de outro usuário: 404 `{"error":"Job de geração de treino não encontrado."}`. Cota estourada: **429** com `Retry-After: 3600` e `{"error":"Limite de gerações de treino atingido. Tente novamente mais tarde."}`. Sem token: 401.

## Contrato Kafka a preservar (o worker Node não será alterado)

| Item | Valor |
|---|---|
| Tópico de pedido | `fitai.workout-generation-requested` (env `KAFKA_WORKOUT_GEN_REQUESTED_TOPIC`), chave = `jobId` em texto |
| Pedido (JSON) | `{jobId, userEmail, level, goal, days, equipment, duration, requestedAt}` (`requestedAt` em ISO-8601) |
| Tópico de resultado | `fitai.workout-generation-result` (env `KAFKA_WORKOUT_GEN_RESULT_TOPIC`), chave = `jobId` |
| Resultado (JSON) | `{jobId, userEmail, status: "DONE"\|"FAILED", workouts, errorMessage, completedAt}` |
| Grupo do consumer | `fitai-backend-workout-results` (env `KAFKA_WORKOUT_GEN_CONSUMER_GROUP`) |
| Auditoria | tópico `fitai.audit-events` (env `KAFKA_AUDIT_TOPIC`), chave = `userEmail`, valor `{eventType, userEmail, occurredAt, details}` |
| Segurança em produção | SASL/SSL com mecanismo PLAIN; local é texto puro no Redpanda (`localhost:9092`) |

## Regras de negócio a reproduzir

- **Enqueue:** conta os jobs do usuário criados na última hora; com **10 ou mais**, devolve 429. A contagem é **no banco**, para funcionar entre instâncias e sobreviver a restart. Cria o job `PENDING` com `requestParams` = JSON do pedido, publica o evento e devolve 202.
- **Publicação síncrona com timeout de 5 s.** Se falhar (broker fora, timeout), o job é marcado `FAILED` na hora com a mensagem `"Não foi possível iniciar a geração de treino. Tente novamente."`, e **a resposta ainda é 202**, com `status: "FAILED"`. Sem `KAFKA_BOOTSTRAP_SERVERS`, o comportamento é esse mesmo (D18).
- **Resultado (consumer):**
  - JSON malformado: loga e descarta, nunca derruba o consumer.
  - Job inexistente: loga e ignora.
  - `status` desconhecido: loga e ignora.
  - `DONE`: grava `resultJson` = lista de treinos e limpa `errorMessage`. `FAILED`: grava `errorMessage` e limpa `resultJson`.
  - Atualiza `updatedAt`. O handler **nunca lança exceção**.
- **Auditoria:** `AuditPublisher` do passo 2 passa a publicar de verdade quando há Kafka; sem Kafka, mantém o log. É **melhor esforço**: nunca quebra o fluxo principal, e a falha só vira `warning`.
- **Leitura do job:** `workouts` é lido do JSON gravado; se o JSON estiver corrompido devolve `null` e loga.

## Arquivos (todos em `backend-fastapi/`)

```
app/core/config.py              # + kafka_bootstrap_servers, kafka_sasl_username/password, nomes de tópicos e grupo
app/core/exceptions.py          # TooManyRequestsError com Retry-After configurável (hoje fixo em 60)
app/messaging/kafka.py          # fábrica de producer/consumer aiokafka (SASL/SSL só se houver credenciais)
app/messaging/audit.py          # + KafkaAuditPublisher (melhor esforço), mantém LoggingAuditPublisher
app/messaging/generation.py     # RequestPublisher (Protocol) + KafkaRequestPublisher + consumer do resultado
app/schemas/generation.py       # WorkoutGenerationRequest (listas fechadas), JobDto, eventos Kafka
app/repositories/generation.py  # job por (id, usuário), contagem na última hora
app/services/generation.py      # enqueue, get_status, handle_result
app/api/routes/generation.py    # as 2 rotas
app/main.py                     # lifespan: sobe e derruba producer e consumer com a aplicação
.env.example                    # + variáveis de Kafka (placeholders)
scripts/contract_test.py        # + cenários de geração
tests/test_generation_*.py, tests/test_messaging_*.py
```

Dependência nova: `aiokafka`. Sem migration: a tabela `workout_generation_jobs` já existe. **Spring, frontend, worker e compose não são alterados.**

## Passos

1. [ ] Config, `aiokafka` e `TooManyRequestsError` com `Retry-After` configurável (a cota usa 3600; o rate limit do auth continua com 60).
2. [ ] Schemas: pedido com listas fechadas, DTO do job, eventos. Testes de validação (um valor inválido por campo, texto parcial como `"4 dias extras"` rejeitado).
3. [ ] Repositório e `get_status`, com isolamento entre usuários.
4. [ ] `enqueue` com um `RequestPublisher` falso: cota, job `PENDING`, falha de publicação gerando `FAILED` com 202.
5. [ ] `handle_result` como função isolada, com testes de todos os ramos (DONE, FAILED, job inexistente, status desconhecido, JSON corrompido).
6. [ ] Implementação real em `aiokafka` (producer com timeout de 5 s; consumer em tarefa de fundo, que nunca morre por exceção).
7. [ ] `lifespan` no `main.py`: conecta Kafka só quando `KAFKA_BOOTSTRAP_SERVERS` está definido, e encerra de forma limpa.
8. [ ] `KafkaAuditPublisher` (melhor esforço) ligado quando há Kafka.
9. [ ] Teste de integração com o **Redpanda do compose** (marcado como `integration`, só roda com `KAFKA_BOOTSTRAP_SERVERS`): publicar um pedido, simular o worker publicando o resultado, e conferir o job virando `DONE`.
10. [ ] `ruff`, `pytest`, `/docs`, README, este plano e o script de contrato.

## Testes

- **Unitários:** validação de cada lista fechada, `handle_result` em todos os ramos, serialização dos eventos (nomes de campo idênticos aos do Spring).
- **Integração (Postgres real, publisher falso):** fluxo completo do `POST` ao `GET`, cota (10 passam, o 11º dá 429 com `Retry-After: 3600`), publicação falhando gera `FAILED` com 202, isolamento entre usuários, 401 sem token.
- **Com Redpanda (opcional, marcado):** ida e volta real. O worker é **simulado** por um produtor de teste, porque não temos chave da Groq.
- Nenhum teste chama a Groq, e nenhum precisa de Kafka por padrão.

## Decisões pendentes

| # | Pergunta | Recomendação |
|---|---|---|
| D14 | **Onde roda o consumer do resultado.** | Dentro do mesmo processo da API, como tarefa de fundo no `lifespan`. É simples e basta para o portfólio. O risco é que, com vários workers do uvicorn, cada um consome (mas o grupo do Kafka divide as partições, então não duplica). Um processo separado fica como evolução. |
| D15 | **O worker Node continua?** | **Sim, sem alterações.** O FastAPI é um substituto do Spring nessa conversa. Reescrever o worker em Python seria outro projeto e quebraria a prova de que os dois backends são intercambiáveis. |
| D16 | **Ordem de commit e publish.** O Spring publica **dentro** da transação, antes do commit; se o worker respondesse antes do commit, o resultado cairia em "job inexistente". Só não acontece porque a Groq demora segundos. | **Commit primeiro, depois publica**, e atualiza para `FAILED` numa segunda transação se a publicação falhar. É um desvio de ordem que elimina a corrida. |
| D17 | **`userEmail` do evento diferente do dono do job.** O Spring só loga `warning` e **aplica o resultado mesmo assim**. | **Descartar** o resultado e logar. Um evento que aponta para o dono errado não deve gravar dados. Desvio de segurança, interno (o tópico não é exposto ao usuário). |
| D18 | **Sem Kafka configurado.** | Igual ao Spring: o `POST` devolve 202 com o job já `FAILED`, e a aplicação sobe normalmente (consumer não inicia). Assim a suíte e o dev local não precisam de broker. |

## Riscos

- **O que não consigo verificar de verdade:** a chamada à Groq. Mesmo com Redpanda no ar, o worker real precisa da chave. Fica como pendência, igual ao Google no passo 2.
- **Compatibilidade de JSON com o worker:** o worker lê `jobId`, `userEmail`, `level`, `goal`, `days`, `equipment`, `duration` e devolve `jobId`, `userEmail`, `status`, `workouts`, `errorMessage`, `completedAt`. Qualquer divergência de nome quebra em silêncio. Mitigação: um teste que compara as chaves com as do worker.
- **`aiokafka` no Windows:** deve haver wheel para Python 3.11, mas é a primeira dependência com extensão nativa. Se falhar, plano B é `confluent-kafka`.
- **Cota e concorrência:** contar e inserir não é atômico, então requisições simultâneas podem passar de 10. O Spring tem o mesmo problema. Documento; um lock consultivo do Postgres resolve se quisermos.
- **Entrega "pelo menos uma vez":** um resultado duplicado reaplica o mesmo estado, o que é inofensivo.
- **Consumer morrendo em silêncio:** a tarefa de fundo precisa capturar toda exceção, reconectar e logar. Teste dedicado.
- **Suíte lenta:** ver "Antes de começar".
- **Segredos:** credenciais SASL só no `.env`; nenhuma do Spring é copiada.

## Critérios de pronto

- [ ] As 2 rotas respondem como o contrato (202, 404, 429 com `Retry-After: 3600`)
- [ ] Os JSONs dos dois tópicos são idênticos aos do Spring (teste de chaves)
- [ ] `handle_result` coberto em todos os ramos e sem lançar exceção
- [ ] Aplicação sobe e testes passam **sem** Kafka; ida e volta confirmada **com** o Redpanda
- [ ] Auditoria publica de verdade quando há Kafka e nunca quebra o fluxo
- [ ] `pytest` verde e `ruff` limpo
- [ ] Nenhum segredo no código
- [ ] Spring, frontend, worker e compose intocados
- [ ] Documentado o que não foi verificado: Groq real e contrato contra o Spring

---

# Passo 6 (resumo)

- **Passo 6:** rotação de segredos, README comparativo Spring × FastAPI e `ARCHITECTURE-FASTAPI.md`.

---

# Histórico

| Data | Evento |
|---|---|
| 2026-11-22 | Decidido migrar para FastAPI como projeto de portfólio, com o backend em paralelo ao Spring |
| 2026-11-22 | Criado o agente `leandro-fit` em `.claude/agents/leandro-fit.md` |
| 2026-11-22 | Passo 1 planejado, aprovado com as recomendadas e executado (7 testes, ruff limpo, `/health` ok) |
| 2026-11-22 | Plano do passo 2 escrito a partir da leitura do módulo de auth do Spring; aguardando decisões D1 a D6 |
| 2026-11-22 | Leandro aprovou D1 a D6 com as recomendações |
| 2026-11-22 | Passo 2 implementado: 6 rotas de `/auth`, `get_current_user`, rate limit, 84 testes passando, ruff limpo |
| 2026-11-22 | Criados o workflow `backend-fastapi.yml` (não executado no GitHub) e `scripts/contract_test.py` (não executado contra o Spring) |
| 2026-11-22 | Decisões de processo: deploy do FastAPI em Railway ou Fly.io; frontend troca só `NEXT_PUBLIC_API_URL`; o Leandro faz os commits (o agente não commita); Obsidian descartado, `plano.md` é o histórico oficial |
| 2026-11-22 | `leandro-fit.md` atualizado com essas decisões, o estado dos passos 1 e 2 e o ambiente Windows |
| 2026-11-22 | Plano do passo 3 escrito a partir da leitura do `WorkoutService`; descoberto o `DELETE /workouts/{id}` (204) e que `lastDone` nunca é preenchido no Spring; aguardando D7 a D10 |
| 2026-11-22 | Leandro aprovou D7 a D10 com as recomendações |
| 2026-11-22 | Passo 3 implementado: 7 rotas de `/workouts`, auditoria, 136 testes passando, ruff limpo, script de contrato estendido (não executado contra o Spring) |
| 2026-11-22 | Plano do passo 4 escrito a partir de `getProgress`, streak e dos serviços de corpo do Spring; D11 a D13 aprovadas com as recomendadas |
| 2026-11-22 | Passo 4 implementado: `/workouts/progress` (suggestion e streak com relógio injetável), CRUDs de medidas, fotos e metas (meta derivada na leitura), 258 testes passando, ruff limpo |
| 2026-11-22 | Conferido o D12: o `round1` do passo 3 já era half-up (Java); movido para `app/core/numbers.py` e reutilizado, com teste parametrizado |
| 2026-11-22 | `scripts/contract_test.py` estendido com cenários do passo 4 (smoke só contra o FastAPI; não executado contra o Spring); `plano-passo-4.md` ficou redundante e não foi apagado |
| 2026-11-22 | Plano do passo 5 escrito (geração de treino + Kafka) para execução em 2026-11-23; aguardando D14 a D18 |
