# Plano da migração FitAI: Spring Boot → FastAPI

Objetivo: portfólio · Pasta: `backend-fastapi/` (o Spring em `backend/` fica intocado) · Última atualização: 2026-11-28

## Visão geral

| Passo | Tema | Status |
|---|---|---|
| 1 | Esqueleto: config, banco async, Alembic, schema, `/health` | ✅ Concluído (2026-11-22) |
| 2 | Autenticação (`/auth`, JWT, Google, rate limit) + CI | 🟡 Implementado (2026-11-22); falta validar a CI no GitHub e o contrato contra o Spring |
| 3 | Workouts e sessions | 🟡 Implementado (2026-11-22); falta rodar o script de contrato contra o Spring |
| 4 | Progress, streak, medidas, fotos e metas | 🟡 Implementado (2026-11-22); falta rodar o script de contrato contra o Spring |
| 5 | Geração de treino por IA + mensageria Kafka | 🟡 Implementado (2026-11-27): ida e volta confirmada com o Redpanda (worker simulado); falta testar com o worker real + Groq e rodar o contrato contra o Spring |
| 6 | Rotação de segredos e README comparativo Spring × FastAPI | 🟡 Documentação feita (2026-11-27: `README-COMPARATIVO.md` e `ARCHITECTURE-FASTAPI.md`); falta a rotação de segredos (ação do Leandro) |

## Plano de hoje (2026-11-27)

Status: **aprovado em 2026-11-27** ("pode seguir"): D14 a D18 conforme as recomendações; `plano-passo-2.md` mantido (sem decisão). Regra nova: `plano.md` e `leandro-fit.md` são atualizados **a cada sub-passo executado**, não só no fim. Meta: fechar o passo 5 (geração por IA + Kafka) e deixar o passo 6 encaminhado. Detalhes técnicos do passo 5 estão na seção "Passo 5" abaixo. O agente não commita; a cada bloco eu sugiro a mensagem de commit.

| Bloco | O que | Quem | Tempo estimado |
|---|---|---|---|
| A | Preparação: subir `postgres` e `redpanda`, rodar `pytest` e anotar o tempo, investigar a suíte lenta (8 min) se continuar assim, atualizar `leandro-fit.md`, silenciar o aviso do alembic | agente | ~40 min |
| B | **Você:** aprovar D14 a D18 (ou "pode seguir com as recomendadas") e decidir sobre apagar o `plano-passo-2.md` | você | 2 min |
| C | Passo 5, passos 1 a 5 do plano: config, `aiokafka`, schemas, repositório, `enqueue` e `handle_result` com publisher falso. Tudo testável sem Kafka | agente | ~2 h |
| D | Passo 5, passos 6 a 9: producer/consumer reais, `lifespan`, auditoria Kafka, teste de ida e volta com o Redpanda (worker simulado) | agente | ~1,5 h |
| E | Fechamento do passo 5: `ruff`, `pytest`, `/docs`, README, cenários no `contract_test.py`, atualizar este plano e o Histórico | agente | ~30 min |
| F | Passo 6 (parte de código): README comparativo Spring × FastAPI e `ARCHITECTURE-FASTAPI.md`. Só se sobrar tempo | agente | ~1 h |

**Progresso de hoje (atualizado a cada sub-passo):**
- [x] A1. `postgres` e `redpanda` no ar. O Docker Desktop estava desligado e foi iniciado pelo agente; a imagem do Redpanda foi baixada; `rpk cluster health` = healthy. O compose publica a porta **9092 do host → 19092 do container** (listener externo), relevante para o bloco D.
- [x] A2. Suíte: hoje a 1ª medição deu **195 s** para 258 testes (não os ~490 s da última vez; o tempo varia bastante com o estado do Docker Desktop). O `--durations` mostrou que o grosso era **setup**, inclusive de testes unitários puros (até 4 s). Causa principal: a fixture autouse `_clean_users` fazia `TRUNCATE users RESTART IDENTITY CASCADE` antes de **cada** teste; o TRUNCATE recria os arquivos das 10 tabelas e índices e custa ~0,2 s mesmo com tabelas vazias (com picos de segundos no disco do Docker/WSL2), contra ~0,02 s de um `DELETE`. Correção: `DELETE FROM users` (todas as FKs têm `ON DELETE CASCADE`) + `setval` das sequências para manter o reinício dos ids; teste-guarda novo em `test_schema.py` confere que toda FK cascateia a partir de `users`. Resultado: **73 s para 259 testes**. Custos restantes (não alterados, porque mudariam o comportamento testado): BCrypt com custo 10 (~0,1 s por hash, um por `register`/`login`; os testes de rate limit fazem 11 cada) e o `engine.dispose()` por teste (necessário porque cada teste tem seu event loop).
- [x] A3. `path_separator = os` no `alembic.ini`; `alembic upgrade head` roda limpo com `-W error::DeprecationWarning` (alembic 1.20.1)
- [x] A4. `leandro-fit.md` atualizado: estado atual (passos 1–4 implementados, 259 testes, passo 5 em andamento, 6 pendente) e nova regra de trabalho "atualizar `plano.md` e Estado atual a cada sub-passo"
- [x] A5. `plano-passo-2.md` mantido (sem decisão do Leandro; não apagado)
- [x] C1. Config Kafka (`kafka_bootstrap_servers`, SASL usuário/senha, 3 tópicos e o grupo, todos opcionais, com os padrões do Spring; `kafka_enabled`), `aiokafka>=0.11` no pyproject (0.15.0 instalou no Windows por wheel, sem plano B), `.env.example` com `KAFKA_BOOTSTRAP_SERVERS` vazio e SASL comentado com `CHANGE_ME`, `conftest.py` força Kafka desligado, `TooManyRequestsError(..., retry_after=60)` com teste de 3600
- [x] C2. `app/schemas/generation.py`: pedido com listas fechadas (igualdade com o texto inteiro, mensagens exatas do Spring), `WorkoutGenerationJobDto`, `GeneratedWorkout/Exercise/Set` (formato do `WorkoutRequest`, sem validação de entrada), eventos de pedido e resultado. Releitura do Spring e do worker confirmou os nomes; 40 testes em `tests/test_generation_schemas.py` (inclui comparação literal das chaves com o `consumer.js` e os records Java)
- [x] C3. `app/repositories/generation.py` (job por id e usuário, job + e-mail do dono para o D17, contagem `created_at >` limite), `app/messaging/generation.py` (`RequestPublisher` Protocol + `UnavailableRequestPublisher`), `app/services/generation.py` (`get_status`, `to_dto`, `read_workouts`), rota `GET /workout-generation-jobs/{id}` registrada no `main.py`; 12 testes (PENDING, DONE, FAILED, `result_json` corrompido → `workouts: null`, outro usuário e inexistente → 404, id inválido → 400, sem token → 401)
- [x] C4. `GenerationService.enqueue` + `POST /workout-generation-jobs` (202): cota de 10/hora contada no banco (`created_at >` agora − 1 h, relógio injetável) com 429 e `Retry-After: 3600`; job PENDING com `request_params` no formato do Jackson; commit antes de publicar (D16, provado por um publisher falso que lê o job numa sessão separada); falha ou exceção do publisher → FAILED numa 2ª transação, ainda 202; sem override, o publisher indisponível dá 202 FAILED (D18). 13 testes novos (cota com 10/11, borda de 1 h exata, por usuário, jobs FAILED contam, 429 não cria job; validação, JSON malformado, 401, isolamento)
- [x] C5. `handle_result(raw, *, session_factory, clock)` em `app/services/generation.py`, função isolada que **nunca lança**: DONE (grava `result_json`, limpa erro), FAILED (grava erro, limpa treinos), PENDING/PROCESSING (só status), job inexistente, sem `jobId`, status desconhecido (inclui minúsculas e `null`), D17 (e-mail diferente, `null` ou com outra caixa → descarta), JSON malformado/bytes inválidos/tipos errados/`completedAt` inválido/tombstone, `jobId` além de int64, fábrica de sessão quebrada. Lê o job com `SELECT ... FOR UPDATE`. 25 testes em `tests/test_generation_result.py`. **Suíte: 350 testes em 102 s; ruff limpo. Bloco C concluído; paro aqui (próximo: bloco D).**
- [x] D6. `app/messaging/kafka.py`: `client_options` (SASL_SSL/PLAIN só com usuário **e** senha, senão PLAINTEXT), `create_producer` (`acks="all"`), `create_result_consumer` (grupo do config, `earliest`, auto commit), `ResultConsumer` (loop que captura toda exceção, loga com traceback, para o consumer, recria e reconecta com backoff 1 s → 30 s; erro do handler numa mensagem só loga e segue) e `KafkaRuntime` (producer compartilhado conectando em segundo plano com backoff, para a API subir com o broker fora). `KafkaRequestPublisher` em `app/messaging/generation.py`: `send_and_wait` com `wait_for` de 5 s, chave = `jobId` em texto, False em timeout, erro ou producer ainda não conectado
- [x] D7. `lifespan` no `main.py`: sem `KAFKA_BOOTSTRAP_SERVERS` guarda no `app.state` o publisher indisponível e o de log (D18) e não cria tarefa; com Kafka sobe o `KafkaRuntime` e liga os publishers Kafka; no fim cancela as tarefas e para producer e consumer. `get_request_publisher` e `get_audit_publisher` leem do `app.state` (com fallback), então os `dependency_overrides` dos testes continuam valendo
- [x] D8. `KafkaAuditPublisher` em `app/messaging/audit.py`: chave = `userEmail`, valor `{eventType, userEmail, occurredAt, details}` (mesma ordem do record `AuditEvent`), `occurredAt` ISO com `Z`; fire-and-forget como o Spring (só espera entrar no buffer, até 2 s; falha de entrega vira `warning` num callback). Sem Kafka continua o `LoggingAuditPublisher`. 21 testes novos em `tests/test_messaging_kafka.py` (fábrica, publishers com timeout/erro/sem producer, auditoria falhando sem quebrar cadastro e login, consumer sobrevivendo a exceção do handler e a queda de conexão, `handle_result` real com lixo, runtime com retry e encerramento limpo, lifespan sem e com Kafka falso)
- [x] D9. `tests/test_generation_kafka_integration.py` (marker `integration` registrado no `pyproject.toml`; pulado se `KAFKA_BOOTSTRAP_SERVERS` não vier do ambiente do processo, guardado no `conftest.py` antes de ser zerado). Endereço do host: **`localhost:9092`** (a 9092 do host cai no listener `external` 19092 do container, que se anuncia como `localhost:9092`; compose não alterado). Tópicos e grupo exclusivos por execução (`it-<uuid>.*`, criados por admin client antes de a app subir). Roda o `lifespan` real: POST → pedido no tópico com chave = jobId e as 8 chaves do worker; produtor de teste simula o worker publicando DONE; o consumer da app aplica e o GET passa a mostrar DONE com os treinos; confere também o `user.registered` no tópico de auditoria e que nenhuma tarefa Kafka sobra. **Passou de verdade contra o Redpanda do compose (3 execuções, ~3–5 s cada).** Comando: `$env:KAFKA_BOOTSTRAP_SERVERS="localhost:9092"; .venv\Scripts\python -m pytest -m integration`. Suíte: **371 passados + 1 pulado em 50 s** sem a variável; **372 passados em 49 s** com ela; ruff limpo. **Bloco D concluído.**
- [x] E. Fechamento do passo 5: `ruff check` e `ruff format --check` limpos (79 arquivos); **`pytest`: 374 passados + 1 pulado em 50 s** (52 s de relógio) sem Kafka e **375 passados em 50 s** com `KAFKA_BOOTSTRAP_SERVERS=localhost:9092`. `/docs`: as 2 rotas com tag `workout-generation`, resumo, descrição, exemplos nos schemas e respostas 202/400/401/429 e 200/400/401/404; **o 422 automático do FastAPI foi tirado do OpenAPI de todas as rotas** (a API responde 400, nunca 422), com 3 testes em `tests/test_openapi.py`. README: seção de geração, "Kafka / Redpanda (opcional)", variáveis Kafka, como rodar o teste `integration`. `.env.example`: comentário do endereço e de que os testes ignoram o `.env` para Kafka (os placeholders `CHANGE_ME` do SASL já estavam). `scripts/contract_test.py`: 12 cenários de geração (POST válido e GET do próprio job comparando só formato, 404, id não numérico, cada campo fora da lista, sem campos, sem token), com só **um** POST válido por backend para não gastar Groq nem cota. Smoke: rodei esses cenários contra um uvicorn real com o Kafka ligado (Redpanda) e o job ficou `PENDING` (publicado; sem worker); **não foi executado contra o Spring**. **Passo 5 implementado.**
- [x] F. Passo 6, parte de documentação: `README-COMPARATIVO.md` (números medidos, stack com as versões instaladas, mapeamento de conceitos Spring → FastAPI, D1–D18 com o porquê, desvios de contrato, Kafka igual/diferente, o que não foi verificado) e `ARCHITECTURE-FASTAPI.md` (camadas, fluxo de uma requisição, fluxo da geração em mermaid, autenticação, erros, regra do `WorkoutSession`, testes e CI, limitações). Conferidos contra o código: 25 `@*Mapping` no Spring e 26 operações no OpenAPI do FastAPI; o Spring não tem springdoc; 136 `@Test` no Spring **contados, não executados**. README aponta para os dois. Nenhum valor de segredo citado. **Rotação de segredos não feita (ação do Leandro).**

**Em paralelo, só você (não bloqueia o agente):**
- [ ] Push da branch `feat/fastapi-backend` e ver o CI no GitHub
- [ ] Rotacionar os segredos (SendGrid, `jwt.secret`, senha do Postgres)
- [ ] Rodar `scripts/contract_test.py` contra o Spring e testar o frontend com `NEXT_PUBLIC_API_URL=http://localhost:8000`

**Ordem e pontos de parada:** A, B, C, D, E, F. Paro ao fim de C e de D para mostrar o resultado. Se o `aiokafka` não instalar no Windows, uso `confluent-kafka` (plano B) e aviso.

**Não vai ser feito hoje:** deploy no Railway/Fly.io, teste com a Groq real (precisa da chave), teste do Google com token real, rotação de segredos (são ações suas).

**Critério de fim do dia:** `pytest` verde e `ruff` limpo, as 2 rotas de geração conforme o contrato, app sobe e testa sem Kafka, ida e volta confirmada com o Redpanda, plano e Histórico atualizados.

## Auditoria do Guardian (2026-11-28)

O repositório **já é público** no GitHub. Não há segredo real nos arquivos pendentes de commit. Resultado: 1 alto, 9 médios, 10 baixos e 1 informativo.

- [ ] **A1 (alto, bloqueia):** um `jwt.secret` literal está no histórico público (commit `1a5dc06`). Ação do Leandro: trocar o `JWT_SECRET` de produção no Spring e na Vercel.
- [x] **M1 (corrigido em 2026-11-28):** o placeholder do `.env.example` passa como `JWT_SECRET` (39 caracteres). Recusar valores começando com `CHANGE`.
- [x] **M2 (corrigido em 2026-11-28):** sem SendGrid, o link de reset (com o token) vai para o log. Criar `APP_ENV` e exigir SendGrid em produção.
- [x] **M3 (corrigido em 2026-11-28):** o access token de 24 h sobrevive ao reset de senha e não há rota de logout. Adicionar `token_version` e `POST /auth/logout`.
- [ ] **M4:** senha do Postgres e portas abertas em todas as interfaces no compose. Ação do Leandro (o agente não altera o compose).
- [ ] **M5 e M6 (LGPD):** falta exclusão de conta (`DELETE /users/me`), os blobs ficam órfãos e o e-mail aparece em logs, nas chaves do Kafka e nos caminhos do Blob.
- [ ] **M7:** a rota de imagem do frontend aceita qualquer store `*.blob.vercel-storage.com` e SVG.
- [ ] **M8:** `npm audit` mostra 1 crítica no `next` (frontend) e 1 no `proxy-addr` (worker).
- [x] **M9 (corrigido em 2026-11-28):** listas e `notes` sem limite de tamanho nos schemas de workout.
- [ ] Baixos B1 a B10 e I1 (pendentes). As 4 correções de texto foram feitas em 2026-11-28 no `ARCHITECTURE-FASTAPI.md` e no `README-COMPARATIVO.md`. Detalhes no relatório do Guardian.

## Correções de segurança (2026-11-28)

Aprovado pelo Leandro: corrigir no FastAPI **M1, M2, M3, M9** e as **4 correções de texto**. Spring, frontend, worker e compose não mudam. O agente não commita.

| Item | Arquivos | Decisão |
|---|---|---|
| M1 | `app/core/config.py`, `.env.example`, `tests/test_config.py` (novo) | Validador do `JWT_SECRET`: recusa valor que comece com `CHANGE` (sem diferenciar maiúsculas, ignorando espaços à esquerda) e exige **32 bytes** UTF-8 ou mais. Mínimo mantido em 32 para não quebrar `.env`/CI existentes: o `.env` local (64 bytes, não começa com `CHANGE`) e o do workflow (`ci-only-...`, 52 bytes) passam, então o workflow **não** muda. O `.env.example` mantém um placeholder `CHANGE_ME...`, agora recusado de propósito. |
| M2 | `app/core/config.py`, `app/services/email.py`, `tests/conftest.py`, testes de e-mail e config | `app_env: Literal["development","test","production"] = "development"` (`APP_ENV`). Em `production` sem `SENDGRID_API_KEY` a validação de settings falha e a app não sobe. Sem SendGrid (dev/test), o log traz o link com o token **mascarado** (6 primeiros caracteres + `...`). O link **completo** só é logado quando `APP_ENV=development` foi definido **explicitamente** (variável ou `.env`), não pelo padrão: um deploy que esqueça `APP_ENV` e a chave não vaza o token. Escolhido em vez de "só em DEBUG" porque o app não configura logging próprio (só WARNING aparece por padrão) e o DEBUG ficaria invisível para o dev ou, se ligado em produção, vazaria. `conftest.py` passa a definir `APP_ENV=test`. |
| M3 | `alembic/versions/0002_user_token_version.py` (novo), `app/models/user.py`, `app/core/security.py`, `app/api/deps.py`, `app/services/auth.py`, `app/api/routes/auth.py`, `tests/test_auth_logout_token_version.py` (novo), testes existentes de JWT | Coluna `users.token_version` (int, not null, default 0) na migration **0002** (só no banco do FastAPI). Claim `ver` no JWT; `get_current_user` recusa token sem `ver` ou com `ver` diferente do banco (401 `"Token inválido ou expirado."`, mesmo corpo do token inválido). Reset de senha incrementa `token_version` (incremento atômico em SQL). **`POST /auth/logout`** (autenticado): incrementa `token_version`, apaga o refresh token e responde **204**. Validade do access token mantida em **24 h** (o `lib/api.ts` só tenta refresh em 401); reduzir fica como recomendação. |
| M9 | `app/schemas/workout.py`, `tests/test_workouts_limits.py` (novo) | Limites folgados: `exercises` ≤ 50, `sets` por exercício ≤ 20, `tags` ≤ 20 (cada uma já ≤ 255), `notes` da sessão ≤ 2000 caracteres; os mesmos 50/20 valem para `exercises`/`sets` do `SessionRequest`. Lidos antes: o frontend não limita nada disso (exercícios e séries são adicionados sem teto, as tags vêm de 6 opções fixas, o `<textarea>` de notas não tem `maxLength`), e o Spring não tem `@Size` nessas listas. Nomes e strings já estavam limitados a 255 (`code` a 2). Erro: 400 `{"error":"Dados inválidos.","fields":{...}}` com a mensagem padrão do Pydantic, igual aos limites de 255 já existentes. |
| Textos | `ARCHITECTURE-FASTAPI.md`, `README-COMPARATIVO.md`, `README.md`, `.env.example` | As 4 correções do Guardian (existência de conta descobrível pelo `/auth/register`; esqueci-a-senha só aproxima o tempo, e o reset agora invalida o access token; placeholder recusado; link só em dev e produção exige SendGrid) + logout, `APP_ENV` e as variáveis novas. |

**Desvios de contrato (todos aditivos ou mais restritivos, sem quebrar o frontend):**
1. `POST /auth/logout` (204) é rota nova; o Spring não tem. O frontend não a chama hoje.
2. Access token emitido pelo FastAPI ganha o claim `ver`; tokens sem `ver` (inclusive de antes desta mudança) passam a dar 401. Na prática: quem estava logado no FastAPI faz login de novo uma vez (o frontend já faz refresh em 401, e o refresh continua válido, então o efeito é transparente).
3. O reset de senha invalida também o access token (no Spring só o refresh).
4. Limites de tamanho em `exercises`, `sets`, `tags` e `notes` (o Spring não limita): 400 acima do teto.

**Riscos:** consulta extra nenhuma (o `get_current_user` já carregava o usuário); `downgrade` da 0002 apaga a coluna (perde só as versões). Não muda o Spring.

**Progresso:**
- [x] M1. Validador em `config.py` (recusa `CHANGE*`, exige 32 bytes, mensagem com o comando para gerar); `.env.example` comentado. Conferidos sem imprimir: o `.env` local e o `JWT_SECRET` do workflow passam, workflow inalterado. 12 testes em `tests/test_config.py` (inclui o placeholder lido do próprio `.env.example` e a contagem por bytes)
- [x] M2. `app_env` (`APP_ENV`) com `model_validator` que derruba a config em `production` sem `SENDGRID_API_KEY`; `Settings.log_full_reset_link` (só `development` **explícito**, via `model_fields_set`); `mask_token` em `services/email.py`; `conftest.py` com `APP_ENV=test`. 5 testes de config (no mesmo `test_config.py`) e 5 de e-mail (mascarado em `test`, mascarado com `development` implícito, completo com `development` explícito, nada do token com SendGrid, `mask_token`); o teste antigo do link cru foi substituído. O `.env` local não tem `APP_ENV`: o Leandro precisa adicionar `APP_ENV=development` para ver o link inteiro
- [x] M3. Migration `0002_user_token_version` (`server_default 0`, NOT NULL; `downgrade` remove a coluna); `User.token_version`; `create_access_token(email, version)` e `decode_access_token` → `AccessClaims(email, version)` exigindo `ver` inteiro (recusa `"0"`, `1.0`, `true`, `null`); `get_current_user` compara com o banco; `_bump_token_version` faz `token_version = token_version + 1` no próprio UPDATE (atômico); reset e `POST /auth/logout` (204, apaga o refresh) incrementam. 10 testes em `tests/test_auth_logout_token_version.py` (reset invalida o access antigo; forgot sozinho não invalida; logout invalida access e refresh e é idempotente com 401; vale para todos os tokens do usuário; login e refresh depois do logout; não afeta outro usuário; logout sem token; token sem `ver`; versão diferente), 2 em `test_security.py` e 1 em `test_schema.py` (default 0 em INSERT cru); testes antigos ajustados para `.email`. No banco de dev: `upgrade head` → `downgrade -1` → `upgrade head` ok (está em `0002`)
- [x] M9. Constantes `MAX_EXERCISES=50`, `MAX_SETS_PER_EXERCISE=20`, `MAX_TAGS=20`, `MAX_NOTES_CHARS=2000` em `schemas/workout.py`; `Field(max_length=...)` em `WorkoutRequest.exercises/tags`, `SessionRequest.exercises/notes` e `ExerciseSessionDto.sets`. O teto de séries do treino ficou num `ExerciseRequestDto` (subclasse usada só na entrada): a resposta continua com `ExerciseDto` sem teto, para um treino antigo com mais séries nunca virar 500 na leitura (no OpenAPI aparece o schema novo `ExerciseRequestDto`, mesmo JSON). Mensagem: a padrão do Pydantic em `fields` (`exercises`, `exercises.0.sets`, `tags`, `notes`), como os limites de 255 já existentes. 10 testes em `tests/test_workouts_limits.py` (no limite passa, acima dá 400, em POST, PUT e sessão)
- [x] Textos. `ARCHITECTURE-FASTAPI.md`: linhas de Login (enumeração ainda possível pelo `/auth/register`), Access token (`ver`, 32 bytes, placeholder recusado), Reset (token mascarado, produção exige SendGrid, tempo só aproximado com um UPDATE a mais, reset invalida o access), linha nova de Logout e de `APP_ENV`, limites de treino, recomendação de validade menor, alembic `0002`. `README-COMPARATIVO.md`: D4 revisado, 27 operações, Alembic `0002`, desvios novos e o parágrafo de enumeração. `README.md`: rota de logout, `ver`, limites, `APP_ENV`, `JWT_SECRET` em bytes e recusa do `CHANGE`. `.env.example`: `APP_ENV=development` com comentários, nota do placeholder e do SendGrid em produção. Desvio 7 do passo 2 marcado como revisado
- [x] Verificação final (ruff, pytest, integração Kafka, `alembic upgrade head` / `downgrade -1`): feita pelo orquestrador (ver Histórico, 414 + 1 pulado, head `0002`)

## Deploy no Railway (2026-11-28)

Escolha do Leandro: **Railway** com o **Postgres do Railway**. O agente só prepara arquivos e docs; criar projeto, serviço e variáveis é ação do Leandro. Spring, frontend, worker e compose não mudam.

| Item | Arquivo | Decisão |
|---|---|---|
| Imagem | `Dockerfile` | `python:3.11-slim`, 2 estágios: o 1º cria um venv e instala o pacote **sem `[dev]`**; o 2º copia só o venv, `app/`, `alembic/` e `alembic.ini`. Usuário `app` sem privilégio. `CMD` em forma shell para expandir `$PORT` (padrão 8000) |
| Proxy | `CMD` do `Dockerfile` | `--proxy-headers --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-*}"`: o Railway não publica os IPs do edge, e o container só recebe tráfego HTTP pelo edge (ou pela rede privada do projeto). Com `*` o uvicorn usa o **1º** valor do `X-Forwarded-For` como `scope.client` e o `X-Forwarded-Proto` como esquema (links `https` corretos). O `scope.client` **não** é usado para segurança: o rate limit, com `TRUST_PROXY_HEADERS=true`, lê o **último** valor do `X-Forwarded-For` direto do header |
| Ignorados | `.dockerignore` | `.env*`, `.venv`, caches, `tests/`, `scripts/` (o `contract_test.py` não roda em produção), `*.md`, `.git`, `*.egg-info` |
| Railway | `railway.json` | `builder: DOCKERFILE`, `preDeployCommand: ["alembic upgrade head"]`, `healthcheckPath: /health`, `restartPolicyType: ON_FAILURE` com 5 tentativas. **Achado na doc oficial (2026-11-28):** o *Config as Code* (`railway.json`) está **depreciado**, "serviços novos não podem aderir" e os arquivos deixam de ser lidos em **2027-01-01**; o substituto é o *Infrastructure as Code* (`.railway/railway.ts`, via CLI). Por isso o `railway.json` fica como referência e o README manda configurar os mesmos valores **no painel** (fonte confiável) |
| Monorepo | README | Root Directory do serviço = `backend-fastapi` |
| `DATABASE_URL` | `app/core/config.py`, `alembic/env.py` | Validador troca só o esquema `postgres://` ou `postgresql://` por `postgresql+asyncpg://`; `postgresql+asyncpg://` passa igual; outro esquema é recusado com mensagem que cita só o esquema. Função `normalize_database_url` reaproveitada no `env.py` (inclusive para `ALEMBIC_DATABASE_URL`). SSL: na rede privada (`*.railway.internal`) não precisa; o asyncpg já usa `sslmode=prefer` por padrão, então a URL pública (TCP proxy) também conecta sem ajuste |
| IP do cliente | README, pendência D19 | A doc oficial do Railway só garante o `X-Real-IP` (e `X-Forwarded-Proto`/`Host`); o comportamento do `X-Forwarded-For` não está documentado (respostas da equipe no fórum divergem entre "sobrescreve" e "acrescenta no fim"). Nos dois casos o **último** valor é o IP que o edge viu, então o código atual serve. Recomendação registrada como **D19 (aguarda o Leandro)**: passar a ler `X-Real-IP` no Railway. Não alterado agora |

**Riscos:** o `railway.json` pode ser ignorado por um serviço novo (mitigado: README manda configurar no painel); se o pre-deploy não for configurado, a app sobe contra um banco vazio e o `/health` passa mas as rotas dão 500; `--forwarded-allow-ips *` torna o `scope.client` controlável pelo cliente (mitigado: nada de segurança usa ele com `TRUST_PROXY_HEADERS=true`).

**Progresso:**
- [x] 1. `Dockerfile` (2 estágios, venv em `/opt/venv`, usuário `app` uid 10001, `CMD` shell com `exec`, `$PORT` e `FORWARDED_ALLOW_IPS` com padrão `*`)
- [x] 2. `.dockerignore` (também ignora `Dockerfile`, `railway.json`, `.github/` e `build/`/`dist/`)
- [x] 3. `railway.json` com os campos conferidos na doc oficial em 2026-11-28 (`$schema` `https://railway.com/railway.schema.json`, `preDeployCommand` em lista como no exemplo da doc, `healthcheckTimeout` 120 s). Depreciação do Config as Code registrada acima
- [x] 4. `normalize_database_url` em `config.py` (validador do `database_url`; só o esquema muda, espaços nas pontas removidos, outro esquema recusado citando só o esquema e só quando ele tem forma de esquema) e usada no `alembic/env.py` também para `ALEMBIC_DATABASE_URL`. 12 testes novos em `test_config.py` (25 no arquivo): `postgres://`, `postgresql://`, já async, com espaços, query preservada, `postgres://` dentro da senha intacto, 4 URLs recusadas sem ecoar a senha, e o `alembic current` real com `postgresql://` pelos dois caminhos do `env.py`. Monorepo: a doc diz que o arquivo de config **não segue o Root Directory** (caminho absoluto `/backend-fastapi/railway.json`)
- [x] 5. Build local (Docker 27.3.1): `docker build -t fitai-fastapi backend-fastapi` ok. Smoke com o Postgres do compose (`host.docker.internal:5434/fitai_fastapi`, URL lida do `.env` por script sem imprimir e **passada como `postgresql://`** para exercitar a normalização; `JWT_SECRET` aleatório gerado na hora; `APP_ENV=development`; `PORT=8000`): `alembic upgrade head` dentro do container rc 0 e `alembic current` = `0002 (head)`; servidor com o `CMD` padrão → `GET /health` **200** `{"status":"ok"}`; processo roda como `uid=10001(app)` e é o PID 1 (`exec` funcionou, `$PORT` expandido); `/app` só tem `alembic/` e `alembic.ini` (sem `.env`, `tests/`, `scripts/`); sem `pytest`/`ruff` na imagem (o `python-dotenv` está, mas é dependência de runtime do `pydantic-settings` e do `uvicorn[standard]`). Container parado e removido. Tamanho: **~90 MB comprimida** (`docker image inspect`), **393 MB** no `docker image ls` (disco, descomprimida); a camada do venv tem 162 MB
- [x] 6. README "Deploy no Railway": aviso da depreciação do Config as Code, passo a passo (projeto, Postgres, serviço do GitHub com Root Directory `backend-fastapi` e Watch Paths `/backend-fastapi/**`, pre-deploy/healthcheck/restart **no painel**, domínio), tabela de variáveis, alerta do Kafka, SSL, IP do cliente e proxy, como conferir, Vercel em Preview
- [x] 7. Checklist do deploy em "O que só você pode fazer → Deploy no Railway"

**Decisão pendente (Leandro):**
- **D19. IP do cliente no Railway.** (a) manter o último valor do `X-Forwarded-For` (hoje; correto nos dois comportamentos relatados do edge, mas o header não é contrato documentado); (b) **recomendado:** setting nova `CLIENT_IP_HEADER` (padrão `x-forwarded-for`, `x-real-ip` no Railway), lido só com `TRUST_PROXY_HEADERS=true`, com testes; o `X-Real-IP` é o que a doc do Railway garante. Mudança pequena em `app/core/rate_limit.py`, sem efeito no contrato HTTP.

## Pendências globais

- ~~Registrar as decisões no Obsidian~~ — descartado: o `plano.md` é o registro oficial (decisão do Leandro, 2026-11-22)
- [ ] **Rotacionar segredos expostos** no Spring e no compose: chave do SendGrid, `jwt.secret` e senha do Postgres. Fazer antes de publicar o repositório. Nenhum deles é copiado para o FastAPI.
- [x] Silenciar o aviso do alembic (`path_separator = os` no `alembic.ini`) (2026-11-27)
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
- [ ] **Testar a geração com o worker real e a Groq** (passo 5): com `KAFKA_BOOTSTRAP_SERVERS=localhost:9092` no `.env` do FastAPI, subir o worker (`../worker`, com a chave da Groq no `worker/.env`) apontando para o mesmo Redpanda e gerar um treino pelo frontend ou pelo `/docs`. Só o worker simulado foi testado. Atenção: o Spring do compose usa o **mesmo grupo de consumo**; com os dois backends no mesmo broker, cada resultado vai para só um deles (e o outro não acha o job no próprio banco).
- [ ] Os 2 pedidos de smoke deixados no tópico real do Redpanda local (desvio 18 do passo 5) serão processados se o worker for ligado; se não quiser gastar 2 chamadas da Groq, recrie o container `fitai-redpanda` antes.

### Antes de tornar o repositório público (passo 6)
- [ ] **Rotacionar os segredos expostos** (nenhum foi copiado para o FastAPI, mas estão no Spring e no compose, e possivelmente no histórico do git):
  - chave do **SendGrid** (gerar nova no painel e revogar a antiga);
  - **`jwt.secret`** do Spring;
  - senha do **Postgres** do compose.
- [ ] Verificar o histórico do git por segredos já commitados (por exemplo com `gitleaks` ou `git log -p | grep`). Se houver, rotacionar mesmo depois de remover do código.
- [x] Decidir o deploy do FastAPI: **Railway** com o Postgres do Railway (2026-11-28). Checklist na seção abaixo.
- [ ] Reconectar o MCP do Obsidian **só se voltar a querer usá-lo** (hoje descartado).

### Deploy no Railway (arquivos prontos; passo a passo no `README.md`, seção "Deploy no Railway")
- [ ] Commitar `Dockerfile`, `.dockerignore`, `railway.json` e as mudanças de `config.py`/`alembic/env.py` e dar push (o Railway builda a partir do GitHub).
- [ ] Rotacionar antes os segredos (A1 do Guardian): o `JWT_SECRET` do Railway é **novo** e a chave do SendGrid deve ser a nova.
- [ ] Criar o projeto no Railway e adicionar o **PostgreSQL** (serviço `Postgres`).
- [ ] Criar o serviço a partir do repositório com **Root Directory `backend-fastapi`** e Watch Paths `/backend-fastapi/**`.
- [ ] No painel do serviço: **Pre-deploy Command** `alembic upgrade head`, **Healthcheck Path** `/health`, **Restart Policy** On Failure (5). Não preencher Start Command. (O `railway.json` tem os mesmos valores, mas o Config as Code está depreciado e pode não ser lido num serviço novo.)
- [ ] Variáveis: `APP_ENV=production`, `DATABASE_URL=${{Postgres.DATABASE_URL}}`, `JWT_SECRET` (gerar com `python -c "import secrets; print(secrets.token_urlsafe(48))"`), `SENDGRID_API_KEY`, `SENDGRID_FROM`, `CORS_ALLOWED_ORIGINS` (lista JSON com o domínio do preview da Vercel), `FRONTEND_URL`, `GOOGLE_CLIENT_ID`, `TRUST_PROXY_HEADERS=true`. Kafka só com broker/grupo **separados** do Spring.
- [ ] Gerar o domínio público e conferir: logs do pre-deploy com `Running upgrade -> 0001` e `-> 0002`, `GET /health` 200, `/docs` abrindo.
- [ ] Vercel: `NEXT_PUBLIC_API_URL=https://<nome>.up.railway.app` **só no Preview** (branch fixa), redeploy do preview e teste das telas com um usuário novo.
- [ ] Responder a **D19** (ler `X-Real-IP` no rate limit ou manter o `X-Forwarded-For`).
- [ ] Até 2027-01-01: se quiser manter configuração versionada, migrar para o Infrastructure as Code do Railway (`railway config migrate`) ou deixar só no painel.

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
7. Em dev (sem `SENDGRID_API_KEY`) o log traz o link de reset com o token cru, conforme D4. **Revisado em 2026-11-28 (M2):** o token sai mascarado, inteiro só com `APP_ENV=development` explícito, e `production` exige a chave.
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

# Passo 5: geração de treino por IA + Kafka 🟡

Status: **implementado (2026-11-27)**. D14 a D18 aprovadas; sub-passos 1 a 10 feitos (374 testes + 1 `integration`, que passou contra o Redpanda). Pendente: worker real com a Groq e contrato contra o Spring. Base: leitura de `WorkoutGenerationController`, `WorkoutGenerationService`, `WorkoutGenerationEventPublisher`, `WorkoutGenerationResultListener`, `KafkaListenerConfig`, `AuditEventPublisher`, dos eventos e DTOs, e do worker Node (`worker/src/*`).

## Antes de começar (5 minutos)

- [x] `docker compose up -d postgres redpanda` e conferir que os dois sobem (o Redpanda roda em `--mode dev-container`, que cria tópicos automaticamente). Feito em 2026-11-27.
- [x] Rodar `pytest` uma vez e anotar o tempo. A suíte levou **8 minutos** no passo 4, contra ~50 s no passo 3. Se continuar lenta, investigar antes de somar mais testes. (2026-11-27: 195 s → 73 s após trocar o TRUNCATE por DELETE na limpeza; ver "Progresso de hoje", A2.)
- [x] Atualizar o [leandro-fit.md](../.claude/agents/leandro-fit.md): ainda diz "84 testes" e trata o passo 3 como pendente. (2026-11-27)
- [ ] Decidir se apaga o `plano-passo-2.md`, que é redundante. (2026-11-27: sem decisão; mantido.)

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

1. [x] Config, `aiokafka` e `TooManyRequestsError` com `Retry-After` configurável (a cota usa 3600; o rate limit do auth continua com 60). (2026-11-27)
2. [x] Schemas: pedido com listas fechadas, DTO do job, eventos. Testes de validação (um valor inválido por campo, texto parcial como `"4 dias extras"` rejeitado). (2026-11-27)
3. [x] Repositório e `get_status`, com isolamento entre usuários. (2026-11-27)
4. [x] `enqueue` com um `RequestPublisher` falso: cota, job `PENDING`, falha de publicação gerando `FAILED` com 202. (2026-11-27)
5. [x] `handle_result` como função isolada, com testes de todos os ramos (DONE, FAILED, job inexistente, status desconhecido, JSON corrompido). (2026-11-27)
6. [x] Implementação real em `aiokafka` (producer com timeout de 5 s; consumer em tarefa de fundo, que nunca morre por exceção). (2026-11-27)
7. [x] `lifespan` no `main.py`: conecta Kafka só quando `KAFKA_BOOTSTRAP_SERVERS` está definido, e encerra de forma limpa. (2026-11-27)
8. [x] `KafkaAuditPublisher` (melhor esforço) ligado quando há Kafka. (2026-11-27)
9. [x] (2026-11-27, passou contra o Redpanda) Teste de integração com o **Redpanda do compose** (marcado como `integration`, só roda com `KAFKA_BOOTSTRAP_SERVERS`): publicar um pedido, simular o worker publicando o resultado, e conferir o job virando `DONE`.
10. [x] `ruff`, `pytest`, `/docs`, README, este plano e o script de contrato. (2026-11-27)

## Testes

- **Unitários:** validação de cada lista fechada, `handle_result` em todos os ramos, serialização dos eventos (nomes de campo idênticos aos do Spring).
- **Integração (Postgres real, publisher falso):** fluxo completo do `POST` ao `GET`, cota (10 passam, o 11º dá 429 com `Retry-After: 3600`), publicação falhando gera `FAILED` com 202, isolamento entre usuários, 401 sem token.
- **Com Redpanda (opcional, marcado):** ida e volta real. O worker é **simulado** por um produtor de teste, porque não temos chave da Groq.
- Nenhum teste chama a Groq, e nenhum precisa de Kafka por padrão.

## Decisões (D14 a D18 aprovadas em 2026-11-27, todas conforme a recomendação)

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

## Descobertas e desvios em relação ao Spring (atualizado a cada sub-passo)

Descobertas da releitura do código (2026-11-27), antes de codar:
- O worker lê os tópicos de `WORKOUT_GEN_REQUESTED_TOPIC`/`WORKOUT_GEN_RESULT_TOPIC` (sem prefixo `KAFKA_`) e usa `KAFKA_SASL_USERNAME`/`KAFKA_SASL_PASSWORD`; o Spring usa `KAFKA_WORKOUT_GEN_*_TOPIC` e `KAFKA_SASL_JAAS_CONFIG`. O FastAPI segue os nomes de tópico do Spring e o par usuário/senha do worker (mais simples que um JAAS). Os valores padrão dos tópicos são iguais nos três.
- O `GlobalExceptionHandler` do Spring manda `Retry-After: 3600` para **qualquer** `TooManyRequestsException`; o 60 do auth vem do filtro. No FastAPI o valor vai na própria exceção.
- O `JobStatus.valueOf` do Spring aceita os 4 nomes, então um resultado com `status: "PROCESSING"` ou `"PENDING"` é aplicado (só troca o status). Reproduzido.
- O worker devolve os treinos via `expandWorkouts` (espalha os campos do treino que a Groq mandou e monta `sets` com `reps`, `weight`, `done:false`, `prev:0`).

Desvios:
1. **Mensagem de campo ausente ou em branco** no pedido: `"não pode estar em branco"` (a mesma do NotBlank do passo 3). O Spring usa a mensagem padrão do Hibernate Validator (depende do locale) e, para string vazia, a escolha entre a do NotBlank e a do Pattern não é determinística. Valor fora da lista usa a mensagem exata do Spring.
2. **Campos extras no resultado do worker são ignorados.** O `ObjectMapper` cru do listener do Spring falha com propriedade desconhecida (`FAIL_ON_UNKNOWN_PROPERTIES`) e descartaria o resultado inteiro se a Groq mandasse um campo a mais no treino (o worker repassa os campos do treino com `...w`). O FastAPI ignora o extra e grava só os campos do `WorkoutRequest`.
3. Coerção numérica: um `reps` com casa decimal (ex.: 10.5) é recusado pelo Pydantic e o resultado é descartado como malformado; o Jackson truncaria para 10. Improvável (o worker usa o número da Groq).
4. `request_params` e `result_json` são gravados em JSON compacto com acentos em UTF-8, como o Jackson.
5. **D16 aplicado:** commit do job PENDING antes de publicar; a marcação FAILED é uma 2ª transação. Se essa 2ª transação falhar (banco caiu entre as duas), o job fica PENDING e a resposta é 500; no Spring a transação única seria desfeita inteira (também 500, sem job).
6. `created_at`/`updated_at` e o `requestedAt` do evento vêm do relógio injetável em UTC (D7/D11); o Spring usa `LocalDateTime.now()` (fuso do servidor) para a cota e `Instant.now()` para o evento.
7. Exceção lançada pelo publisher também vira FAILED com 202 (o contrato do `RequestPublisher` é devolver False, mas a rota nunca responde 500 por isso).
8. A cota continua não atômica (contar e inserir em passos separados), como no Spring: requisições simultâneas podem passar de 10. Registrado nos riscos; não tratado.
9. **D17 aplicado:** `userEmail` do resultado diferente do dono (comparação exata, como o `equals` do Java; `null` também conta como diferente) → descartado e logado. O Spring aplicaria.
10. Tombstone (valor `null` no Kafka) e `jobId` ausente são descartados com log; no Spring o `findById(null)` lançaria e o listener só logaria (mesmo efeito).
11. O log de payload malformado é truncado em 500 caracteres (o Spring loga o payload inteiro).
12. ~~Até o bloco D, a rota usa sempre o `UnavailableRequestPublisher`~~ (resolvido no D7: a rota pega o publisher do `app.state`, preenchido pelo `lifespan`).
13. **Broker fora do ar na subida:** o producer conecta em segundo plano com backoff; até conectar, o `POST` devolve 202 `FAILED` e a auditoria só loga `warning`. A app nunca deixa de subir por causa do Kafka (o `KafkaTemplate` do Spring também conecta de forma preguiçosa; equivalente na prática).
14. **Consumer:** `enable_auto_commit=True` do aiokafka (commit periódico do offset), entrega "pelo menos uma vez"; o Spring usa o modo de ack padrão do container (commit por lote). Reprocessar um resultado é inofensivo (reaplica o mesmo estado). Uma exceção no loop recria o consumer com backoff de 1 s a 30 s; o `@KafkaListener` do Spring tem o próprio retry do container.
15. **Auditoria:** o `occurredAt` passa a sair como `2026-11-27T12:00:00.123456Z` (antes o log usava `+00:00`). O formato exato que o Jackson do Spring escreve para `Instant` (ISO com `Z`, 3/6/9 casas) não foi verificado contra um evento real do Spring. `details` vai como veio (o Spring também manda o mapa como recebido).
16. `acks="all"` no producer (o padrão do cliente Java ≥ 3.0 também é `all`).
17. **OpenAPI sem 422** (bloco E): o `/docs` do FastAPI listava um 422 automático em todas as rotas, mas a API responde 400 (handler global). O `main.py` tira o 422 do schema gerado. Só documentação; nenhum comportamento muda.
18. No smoke do bloco E, 2 pedidos de geração foram publicados no tópico **real** `fitai.workout-generation-requested` do Redpanda local (usuário `smoke-…@example.com` no banco `fitai_fastapi`). Se o worker for ligado com a chave da Groq nesse broker, ele vai processá-los (2 chamadas). O Redpanda do compose não tem volume, então recriar o container limpa o tópico.

## Critérios de pronto

- [x] As 2 rotas respondem como o contrato (202, 404, 429 com `Retry-After: 3600`) (verificado por testes; contra o Spring real, não)
- [x] Os JSONs dos dois tópicos são idênticos aos do Spring (teste de chaves + ida e volta real com o Redpanda, D9)
- [x] `handle_result` coberto em todos os ramos e sem lançar exceção
- [x] Aplicação sobe e testes passam **sem** Kafka; ida e volta confirmada **com** o Redpanda (worker simulado)
- [x] Auditoria publica de verdade quando há Kafka (conferido no tópico pelo teste `integration`) e nunca quebra o fluxo
- [x] `pytest` verde e `ruff` limpo
- [x] Nenhum segredo no código (SASL só por variável; `.env.example` com `CHANGE_ME`)
- [x] Spring, frontend, worker e compose intocados
- [x] Documentado o que não foi verificado: worker real + Groq e contrato contra o Spring (README e este plano)

---

# Passo 6 (resumo)

- **Passo 6:** rotação de segredos, README comparativo Spring × FastAPI e `ARCHITECTURE-FASTAPI.md`.
- [x] `README-COMPARATIVO.md` (2026-11-27)
- [x] `ARCHITECTURE-FASTAPI.md` (2026-11-27)
- [ ] Rotação de segredos (SendGrid, `jwt.secret`, senha do Postgres) e varredura do histórico do git: **ação do Leandro** (ver "O que só você pode fazer")
- [ ] Depois de rodar o contrato contra o Spring e a CI no GitHub, atualizar a seção "O que não foi verificado" do comparativo com os resultados reais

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
| 2026-11-27 | Leandro aprovou o plano de hoje e D14 a D18 com as recomendadas; `plano-passo-2.md` mantido |
| 2026-11-27 | A1: Docker Desktop iniciado, `postgres` e `redpanda` no ar (Redpanda healthy; host 9092 → container 19092) |
| 2026-11-27 | A2: suíte lenta diagnosticada (TRUNCATE CASCADE por teste no `conftest.py`); trocado por DELETE + `setval`, com teste-guarda de cascata: 195 s → 73 s (259 testes) |
| 2026-11-27 | A3: `path_separator = os` no `alembic.ini`; `alembic upgrade head` sem aviso |
| 2026-11-27 | A4/A5: `leandro-fit.md` com estado atual (passos 1–4, 259 testes, passo 5 em andamento) e regra de atualizar a cada sub-passo; `plano-passo-2.md` mantido. Bloco A concluído |
| 2026-11-27 | C1: config Kafka opcional, `aiokafka` 0.15.0 instalado (wheel no Windows), `Retry-After` configurável na `TooManyRequestsError` |
| 2026-11-27 | C2: schemas de geração (listas fechadas, DTO, eventos), 40 testes; desvios 1–4 do passo 5 registrados (mensagem de branco, extras ignorados, coerção, JSON compacto) |
| 2026-11-27 | C3: repositório de jobs, `RequestPublisher` + publisher indisponível, `get_status` e `GET /workout-generation-jobs/{id}` com isolamento; 12 testes |
| 2026-11-27 | C4: `enqueue` e `POST /workout-generation-jobs` (202, cota 10/h com 429 + `Retry-After: 3600`, D16, D18); 13 testes; desvios 5–8 registrados |
| 2026-11-27 | C5: `handle_result` isolado e à prova de exceção (todos os ramos, D17); 25 testes. Bloco C concluído: 350 testes em 102 s, ruff limpo. Parada para revisão antes do bloco D |
| 2026-11-27 | Bloco C verificado pelo orquestrador (350 testes, ruff limpo). Leandro mandou fazer D, E e F; o agente foi interrompido com o fim da sessão **antes de alterar qualquer arquivo** (nenhum arquivo modificado depois do bloco C). D, E e F continuam pendentes |
| 2026-11-28 | Blocos D, E e F concluídos pelo agente e verificados pelo orquestrador: 374 testes passando + 1 pulado (75 s), teste de integração com o Redpanda passando (4,6 s), ruff limpo, nenhum segredo real |
| 2026-11-28 | Auditoria do Guardian: repositório já é público; 1 alto (JWT no histórico), 9 médios, 10 baixos. Registrada na seção "Auditoria do Guardian" |
| 2026-11-27 | D6–D8: `app/messaging/kafka.py` (fábrica, `ResultConsumer` que nunca morre, `KafkaRuntime`), `KafkaRequestPublisher` (5 s, chave = jobId), `lifespan` no `main.py` (Kafka só com bootstrap), `KafkaAuditPublisher` melhor esforço; 21 testes unitários sem broker; desvios 13–16 registrados |
| 2026-11-27 | D9: teste `integration` com o Redpanda do compose (`localhost:9092`, tópicos isolados, worker simulado): POST → pedido no tópico → resultado DONE → GET DONE, mais auditoria real. Passou 3 vezes. Suíte 371 + 1 pulado em 50 s (372 em 49 s com Kafka). Bloco D concluído |
| 2026-11-27 | E: ruff limpo, 374 + 1 pulado em 50 s (375 com Kafka); `/docs` conferido e 422 removido do OpenAPI; README (Kafka/Redpanda, variáveis, teste `integration`), `.env.example`, 12 cenários de geração no `contract_test.py` (smoke só contra o FastAPI). **Passo 5 implementado** |
| 2026-11-27 | F: `README-COMPARATIVO.md` e `ARCHITECTURE-FASTAPI.md` escritos com números e fatos conferidos no código. Passo 6: falta só a rotação de segredos (Leandro). Fim dos blocos D, E e F: ruff limpo, 374 + 1 pulado em ~50 s |
| 2026-11-28 | Verificação final dos blocos D–F: ruff limpo (81 arquivos), `pytest` 374 passados + 1 pulado, mas em **131 s** (as rodadas do bloco E deram 50 s; mesma variação do Docker Desktop vista no A2, sem mudança de código entre elas) |
| 2026-11-28 | Leandro aprovou corrigir M1, M2, M3, M9 e as 4 correções de texto; plano registrado na seção "Correções de segurança (2026-11-28)" |
| 2026-11-28 | M1: `JWT_SECRET` começando com `CHANGE` é recusado e o mínimo passa a ser 32 bytes; 12 testes em `test_config.py`; workflow e `.env` local continuam válidos |
| 2026-11-28 | M2: `APP_ENV` (padrão `development`); produção não sobe sem `SENDGRID_API_KEY`; sem SendGrid o token sai mascarado no log, inteiro só com `APP_ENV=development` explícito; 10 testes |
| 2026-11-28 | M3: migration `0002` (`users.token_version`), claim `ver` no JWT conferido no `get_current_user`, reset incrementa a versão, `POST /auth/logout` (204, rota nova); 13 testes novos; validade de 24 h mantida |
| 2026-11-28 | M9: tetos de 50 exercícios, 20 séries por exercício, 20 tags e 2000 caracteres em `notes` (400 com `fields`); 10 testes; desvio registrado (o Spring não limita) |
| 2026-11-28 | Textos: as 4 correções do Guardian em `ARCHITECTURE-FASTAPI.md` e `README-COMPARATIVO.md`, mais logout, `APP_ENV` e limites nesses docs, no `README.md` e no `.env.example` |
| 2026-11-28 | Ajuste extra: `hide_input_in_errors=True` nas settings (o erro de boot não repete o valor recusado, como um segredo curto). O agente travou na verificação final; o orquestrador verificou: ruff limpo (85 arquivos), 414 passados + 1 pulado (187 s), integração Kafka passando, `alembic downgrade -1` / `upgrade head` ok (head `0002`) |
| 2026-11-28 | Deploy escolhido: **Railway** (com Postgres do Railway). Preparação dos arquivos de deploy entregue ao leandro-fit |
| 2026-11-28 | Plano do deploy registrado ("Deploy no Railway (2026-11-28)"). Achado na doc oficial: `railway.json` (Config as Code) depreciado, serviços novos não aderem, leitura termina em 2027-01-01; arquivo de config não segue o Root Directory |
| 2026-11-28 | `Dockerfile` (2 estágios, uid 10001, `$PORT`, `--proxy-headers`), `.dockerignore` e `railway.json` criados |
| 2026-11-28 | `normalize_database_url` (`postgres://`/`postgresql://` → `postgresql+asyncpg://`) no `config.py` e no `alembic/env.py`; 12 testes novos (inclui `alembic current` real com `postgresql://`) |
| 2026-11-28 | Build local e smoke no container: migration ok (head `0002`), `/health` 200, roda como `app` (uid 10001) no PID 1; imagem ~90 MB comprimida (393 MB em disco) |
| 2026-11-28 | README "Deploy no Railway" e checklist do Leandro; D19 (ler `X-Real-IP`) registrada como pendente |
| 2026-11-28 | Orquestrador verificou: ruff limpo (85 arquivos), 426 passados + 1 pulado (135 s), nenhum segredo nos arquivos pendentes. D19 decidida (Leandro delegou as decisões): **não implementar agora**, porque o último valor do `X-Forwarded-For` já é correto nos dois comportamentos do proxy; revisar depois do primeiro deploy real. B8 do Guardian: `permissions: contents: read` no `backend-fastapi.yml`. CI ainda não rodou: o workflow só dispara em push na `main` ou em PR para a `main` |
| 2026-11-28 | Leandro abriu o **PR #15** (`feat/fastapi-backend` → `main`) com o commit `eab3e73` (passos 1–4). **CI verde no GitHub** pela primeira vez: `test` (FastAPI, 52 s), `backend` e `frontend` (ci.yml) e Vercel. O passo 5, as correções de segurança e o deploy ainda não foram commitados |
| 2026-11-28 | Leandro commitou e deu push do `574225d` (passo 5, segurança, docs, deploy Railway) no PR #15. **CI verde**: `test` (FastAPI, 1m05), `backend`, `frontend` e Vercel. Próximo: deploy no Railway (ação do Leandro) |
| 2026-11-30 | Deploy no Railway: 1ª tentativa falhou (Root Directory vazio, Railpack na raiz); 2ª buildou pelo Dockerfile mas não subiu (variáveis ausentes). **Bug de contrato achado:** o frontend confere o JWT no próprio Next (`lib/auth-jwt.ts`: `proxy.ts` e rotas de fotos) escolhendo HS256/384/512 pelo tamanho do segredo, como o `Keys.hmacShaKeyFor` do Spring; o FastAPI assinava sempre HS256, então um segredo de 48+ bytes quebraria login/fotos. Corrigido: `security.jwt_algorithm` (mesma regra, um só algoritmo aceito na decodificação), 3 testes novos, 429 passados + 1 pulado, ruff limpo. A Vercel precisa do **mesmo `JWT_SECRET`** do Railway. Não commitado |
| 2026-11-28 | Verificação do deploy: ruff limpo (85 arquivos), `pytest` **426 passados + 1 pulado** (89 s). A 1ª rodada (280 s, logo após o build da imagem) teve 1 `TimeoutError` no setup de `test_session_validation` (conexão com o Postgres do Docker); o arquivo passou sozinho (17) e a suíte inteira passou na 2ª rodada. Deploy real no Railway não feito (ação do Leandro) |
