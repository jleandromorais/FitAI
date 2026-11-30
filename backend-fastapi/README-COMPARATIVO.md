# FitAI: Spring Boot × FastAPI

O mesmo backend escrito duas vezes. O original em **Spring Boot** (`../backend`) continua sendo a fonte da verdade do contrato. A versão em **FastAPI** (`backend-fastapi/`) foi migrada um módulo por vez, sem mudar o frontend: para trocar de backend, basta mudar `NEXT_PUBLIC_API_URL`. Os dois conversam com o **mesmo worker Node** pelo Kafka, com os mesmos tópicos e os mesmos JSONs.

Este documento resume o que foi feito e por quê. Os números vêm de medições locais. O que não foi verificado tem uma seção própria no fim.

## Resumo em números

| | Spring Boot (`backend/`) | FastAPI (`backend-fastapi/`) |
|---|---|---|
| Rotas de negócio | 25 (contadas pelas anotações `@*Mapping`) | as mesmas 25 + `GET /health` + `POST /auth/logout` (27 operações no OpenAPI; o logout é rota nova, de 2026-11-28) |
| Código de produção (`wc -l`, com comentários) | 3.572 linhas em 74 arquivos `.java` | 3.648 linhas em 48 arquivos `.py` |
| Código de teste (`wc -l`) | 2.911 linhas em 16 arquivos | 4.081 linhas |
| Testes | 136 métodos `@Test` (contados por `grep`, **não executados** nesta migração) | **374 testes + 1 de integração com Kafka** (medidos) |
| Banco nos testes | H2 em memória | PostgreSQL 16 real (o do compose) |
| Tempo da suíte | não medido | **~50 s** (Windows 11, Postgres no Docker Desktop) |
| Teste de ida e volta com Kafka | não existe | 1 teste `integration` contra o Redpanda: **passou**, ~3 a 5 s |

O FastAPI tem mais casos de teste porque muitos são parametrizados: um caso por valor inválido de cada lista fechada, um por borda de faixa e um por ramo do `handle_result`. A suíte chegou a levar 195 s. O motivo era um `TRUNCATE ... CASCADE` por teste; trocado por `DELETE` + `setval`, ela caiu para 73 s (detalhes no `plano.md`, bloco A2).

## Stack

| Camada | Spring Boot | FastAPI |
|---|---|---|
| Linguagem | Java 21 | Python 3.11 |
| Framework web | Spring Boot 4.0.6 (`spring-boot-starter-webmvc`) | FastAPI 0.165 (Starlette 1.10) + Uvicorn 0.54 |
| Validação | Bean Validation (`spring-boot-starter-validation`) | Pydantic 2.14 |
| Persistência | Spring Data JPA (Hibernate) | SQLAlchemy 2.1 (async) + asyncpg 0.32 |
| Migrations | Flyway (V1 a V8) | Alembic 1.20 (`0001`, equivalente consolidado de V1 a V8, e `0002`, `users.token_version`, só no FastAPI) |
| Segurança | Spring Security + `JwtFilter` + jjwt 0.12.6 | `Depends(get_current_user)` + PyJWT 2.15 + bcrypt 5.0 |
| Login Google | `google-api-client` 2.2.0 | `google-auth` 2.63 |
| Mensageria | spring-kafka (`KafkaTemplate`, `@KafkaListener`) | aiokafka 0.15 |
| Configuração | `application.properties` + `@Value` | pydantic-settings 2.16 + `.env` |
| Testes | JUnit 5, Mockito, MockMvc, H2 | pytest 9.2, pytest-asyncio 1.5, httpx 0.28 (`ASGITransport`) |
| Lint/format | (não configurado no Gradle) | ruff 0.17 (`check` + `format`) |
| CI | `.github/workflows/ci.yml` | `.github/workflows/backend-fastapi.yml` (Postgres 16, ruff, alembic, pytest) |

## Mapeamento de conceitos

| Spring Boot | FastAPI neste projeto | Onde |
|---|---|---|
| `@RestController` + `@RequestMapping` | `APIRouter` com `prefix` e `tags` | `app/api/routes/*.py` |
| Injeção por construtor (`@Service`, `@RequiredArgsConstructor`) | `Depends(...)` montando o serviço por request | `get_generation_service`, `get_db` |
| Bean Validation (`@NotBlank`, `@Size`, `@Pattern`, `@PastOrPresent`) | Pydantic v2 (`Field`, `field_validator`, `Annotated`) | `app/schemas/*.py` |
| DTOs / records com Jackson camelCase | `BaseModel` com `alias_generator=to_camel` | `CamelModel` |
| Entidades JPA | Modelos SQLAlchemy 2.0 (`Mapped[...]`) | `app/models/` |
| Spring Data `JpaRepository` | Classes de repositório com `select(...)` explícito e `selectinload` | `app/repositories/` |
| `@Transactional` | Sessão por request e `await db.commit()` explícito | serviços |
| Flyway `V1..V8__*.sql` | Alembic `0001_initial_schema` | `alembic/versions/` |
| Spring Security filter chain + `JwtFilter` | Dependência `get_current_user` (Bearer → `User`, sempre 401) | `app/api/deps.py` |
| `RateLimitFilter` | Middleware ASGI próprio | `app/core/rate_limit.py` |
| `@RestControllerAdvice` / `GlobalExceptionHandler` | `add_exception_handler` para `AppError`, validação, HTTP e `Exception` | `app/core/error_handlers.py` |
| `KafkaTemplate.send(...).get(5, SECONDS)` | `asyncio.wait_for(producer.send_and_wait(...), 5)` | `KafkaRequestPublisher` |
| `@KafkaListener` + `KafkaListenerConfig` (autoStartup só com bootstrap) | `ResultConsumer` como tarefa de fundo no `lifespan`, criada só com `KAFKA_BOOTSTRAP_SERVERS` | `app/messaging/kafka.py`, `app/main.py` |
| `SmartLifecycle` do container Kafka | `lifespan` (`asynccontextmanager`) que sobe e derruba producer e consumer | `app/main.py` |
| `@Value("${...}")` | `Settings` (pydantic-settings), `get_settings()` com `lru_cache` | `app/core/config.py` |
| `LocalDateTime.now()` direto nos serviços | Relógio injetável (`get_clock`) em UTC | `app/core/clock.py`, `api/deps.py` |
| `@SpringBootTest` + MockMvc + H2 | `httpx.AsyncClient(ASGITransport(app))` + Postgres real | `tests/conftest.py` |
| `@MockBean` | `app.dependency_overrides[...]` e fakes | testes |
| (sem OpenAPI: o `build.gradle` não tem springdoc) | OpenAPI nativo do FastAPI (`/docs`), com tags, descrições e exemplos nos schemas | rotas e schemas |

## Decisões (D1 a D18) e o porquê

Todas foram aprovadas pelo Leandro conforme a recomendação. O texto completo está no `plano.md`.

| # | Decisão | Por quê |
|---|---|---|
| D1 | Rota protegida sem token válido responde **401** | O frontend só tenta o refresh com 401. O Spring tende a devolver 403 (não verificado). |
| D2 | Segredo JWT **novo**, só no `.env` | Não compartilhar segredo entre backends; quem troca de backend faz login de novo (os bancos são separados). |
| D3 | Auditoria começou como interface que só loga | Desacoplar a auditoria da entrega do Kafka, que veio no passo 5. |
| D4 | SendGrid via `httpx`; sem chave, nada é enviado e o link de reset vai para o log | O dev local funciona sem conta externa. Revisado em 2026-11-28 (Guardian, M2): o token sai mascarado no log, e só aparece inteiro com `APP_ENV=development` explícito; com `APP_ENV=production` a app não sobe sem `SENDGRID_API_KEY`. |
| D5 | Script de contrato fora da CI | Ele exige os dois backends no ar. |
| D6 | Senha acima de 72 bytes: 400 | O BCrypt ignora o excedente em silêncio. Restrição nova. |
| D7 | `executedAt` em UTC | Evita que o dia do streak dependa do fuso do servidor. |
| D8 | `lastDone` continua `null` | O Spring nunca o preenche; mudar quebraria o contrato. |
| D9 | `exerciseId`/`setIndex` inválido na sessão é ignorado, com log | Igual ao Spring, para não quebrar o frontend. |
| D10 | `days` fora de 1 a 3650 responde 400 **com** `fields` | Consequência do handler único; inofensivo para o frontend. |
| D11 | "Hoje" é sempre em UTC | Coerente com o D7. Limitação documentada para quem treina à noite no Brasil. |
| D12 | Arredondamento meio-para-cima do `Math.round` do Java | O `round()` do Python arredonda para o par (2,25 daria 2,2). |
| D13 | `volumePerWorkout` em ordem de id | O Spring não tem `ORDER BY`; ficar determinístico. |
| D14 | Consumer do resultado dentro do processo da API (`lifespan`) | Simples. O grupo do Kafka divide as partições entre instâncias. |
| D15 | O worker Node **não muda** | Prova que os dois backends são intercambiáveis diante do mesmo worker. |
| D16 | Commit do job **antes** de publicar o pedido | O Spring publica dentro da transação, o que abre uma corrida se o worker responder antes do commit. |
| D17 | Resultado com `userEmail` diferente do dono é **descartado** | O Spring só loga e aplica. Aqui um evento inconsistente não grava dados. |
| D18 | Sem Kafka: 202 com o job já `FAILED`, e a app sobe normalmente | Igual ao Spring. A suíte e o dev local não precisam de broker. |

## Desvios de contrato conhecidos

Todos registrados no `plano.md`. Nenhum foi conferido contra o Spring rodando (ver abaixo).

- **401 em vez de 403** sem token (D1).
- O nome de campo aninhado em `fields` usa ponto (`exercises.0.name`); o Spring usa colchetes (`exercises[0].name`). O frontend só mostra a mensagem.
- `fields` presente no 400 de `days` (D10). Data em formato inválido responde 400 com `fields` (o Spring provavelmente responderia "Corpo da requisição inválido.").
- Limite de 255 caracteres em nomes e tags (no Spring estouraria o banco com 500). Id acima de int64 ou não numérico responde 400 (no Spring, 500 ou outro formato).
- Tags duplicadas são deduplicadas.
- Datas e horas em UTC (D7, D11). O formato exato que o Jackson do Spring escreve para `executedAt`, `createdAt` e `occurredAt` não foi comparado.
- `TRUST_PROXY_HEADERS` vem `false` por padrão (no Spring, `true`).
- Login Google sem `GOOGLE_CLIENT_ID` é recusado. Sem `name` no token, usa a parte local do e-mail (no Spring daria 500).
- Geração por IA: ordem commit → publish (D16); descarte por e-mail divergente (D17); campos extras vindos da Groq são ignorados (o `ObjectMapper` do listener do Spring falharia e descartaria o resultado inteiro); `reps` com casa decimal é recusado (o Jackson truncaria); a mensagem de campo em branco é fixa ("não pode estar em branco").
- Auditoria publicada depois do commit (o Spring publica dentro da transação).
- O `/docs` não lista 422, porque a API nunca responde 422 (a validação vira 400). É só documentação.
- **Correções de segurança (2026-11-28, auditoria do Guardian):**
  - `POST /auth/logout` (204) é rota nova; o Spring não tem. Invalida os access tokens e o refresh do usuário.
  - O access token tem o claim `ver` (`users.token_version`, migration `0002`, só no banco do FastAPI). Token sem `ver` dá 401. O reset de senha invalida também o access token (no Spring, só o refresh).
  - `exercises` ≤ 50, `sets` ≤ 20 por exercício, `tags` ≤ 20 e `notes` ≤ 2000 caracteres (o Spring não limita).
  - `JWT_SECRET` começando com `CHANGE` ou com menos de 32 bytes impede a app de subir. O placeholder do `.env.example` não serve para produção nem para dev.
  - `APP_ENV=production` exige `SENDGRID_API_KEY`.
- **Enumeração de contas:** o login não revela contas pelo tempo de resposta (sempre roda um BCrypt), mas o `/auth/register` responde "Email já cadastrado.", como no Spring, então a existência de uma conta ainda é descobrível pelo cadastro. O `forgot-password` só **aproxima** o tempo dos dois ramos (e-mail em segundo plano; não medido, e o ramo com conta faz um UPDATE a mais).

## Kafka: o que é igual e o que mudou

- **Igual:** tópicos `fitai.workout-generation-requested`, `fitai.workout-generation-result` e `fitai.audit-events`; chave = `jobId` em texto (pedido) e = e-mail (auditoria); grupo `fitai-backend-workout-results`; `auto-offset-reset=earliest`; timeout de 5 s na publicação do pedido; auditoria em regime de melhor esforço; SASL_SSL/PLAIN em produção e PLAINTEXT local.
- **Comprovado:** um teste de integração sobe o `lifespan` real contra o Redpanda do compose. Ele faz o `POST`, lê o pedido no tópico (chave e as 8 chaves do JSON), simula o worker publicando `DONE`, vê o `GET` virar `DONE` e confere o evento `user.registered` no tópico de auditoria.
- **Diferente:** o producer conecta em segundo plano, então a API sobe mesmo com o broker fora. O consumer usa auto commit do aiokafka e reconecta com backoff de 1 s a 30 s; uma exceção nunca o derruba. As credenciais SASL vêm como usuário e senha (`KAFKA_SASL_USERNAME`/`PASSWORD`, os mesmos nomes do worker), e não como string JAAS.

## O que não foi verificado

- **Contrato contra o Spring rodando:** `scripts/contract_test.py` tem cenários de todos os módulos, mas só foi executado contra o FastAPI (smoke). Os desvios acima vêm da leitura do código do Spring, não de respostas reais.
- **Suíte do Spring:** os 136 `@Test` foram contados, não executados.
- **CI no GitHub:** o workflow existe e o YAML é válido, mas nunca rodou no GitHub.
- **Worker real + Groq:** só o worker simulado. Falta a chave.
- **Login Google com token real** e **envio real pelo SendGrid:** só com mocks.
- **Frontend apontado para o FastAPI** e Playwright: não executados.
- **Deploy** (Railway ou Fly.io): não feito.
- **Vários workers do uvicorn ou várias instâncias:** o rate limit é em memória (multiplica por processo, como no Spring) e a cota de geração não é atômica (também como no Spring).
- **Encerramento gracioso sob o uvicorn real:** coberto pelos testes do `lifespan`, mas não observado com Ctrl+C num servidor de verdade.
- **Rotação de segredos expostos no Spring e no compose:** é uma ação do Leandro, ainda pendente. Nenhum desses segredos foi copiado para o FastAPI.
