# Plano — Passo 2: autenticação + CI

Status: **aguardando aprovação** · Objetivo: portfólio · Base: leitura de `AuthController`, `AuthService`, `JwtUtil`, `JwtFilter`, `RateLimitFilter`, `GoogleTokenVerifier`, `EmailService`, `GlobalExceptionHandler`, `SecurityConfig` e dos DTOs de auth do Spring.

## 1. Resumo

Migrar o módulo `/auth` inteiro (6 rotas) para FastAPI, mantendo o contrato HTTP do Spring. Entram também a dependência `get_current_user` (usada pelos passos 3 a 5), o rate limit de `/auth/*` e um workflow de CI para o `backend-fastapi`.

## 2. Contrato a preservar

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

## 3. Regras de segurança a reproduzir (estão no Spring e valem como requisito)

- **JWT access token:** HS256, `sub` = email, `iat`, `exp` (padrão 24h, `JWT_EXPIRATION`).
- **Refresh token:** opaco, 48 bytes aleatórios em base64url sem padding, validade de 7 dias. No banco vai só o **hash SHA-256 em hex**; o valor cru só vai na resposta. Há um refresh por usuário, sobrescrito a cada login ou refresh (sem lista de dispositivos).
- **Reset token:** mesma geração e mesmo hash, validade de 30 min. O valor cru vai só no e-mail. Ao resetar: troca a senha, apaga o reset e **invalida o refresh token**.
- **BCrypt:** senhas já existentes são BCrypt do Spring (`$2a$`). Uso a lib `bcrypt` direto, sem `passlib` (sem manutenção). Assim hashes antigos continuam válidos.
- **Timing:** no login, sempre roda o BCrypt, contra um hash descartável quando o email não existe ou a conta é Google-only. Isso evita enumeração de contas. O `forgot-password` envia o e-mail em segundo plano para manter o mesmo tempo de resposta nos dois ramos.
- **Google:** verificar o `idToken` com `google-auth` (audience = `GOOGLE_CLIENT_ID`), exigir `email_verified`, achar usuário por `google_id` ou por email, vincular `google_id` se estiver vazio e recusar se divergir. Conta Google-only (sem senha) não recebe e-mail de reset.
- **Rate limit:** 10 requisições por 60 s por IP em `/auth/*`, janela em memória, com limpeza periódica. `X-Forwarded-For` (último valor da lista) só é usado quando `TRUST_PROXY_HEADERS=true`. Implemento como middleware próprio em vez de `slowapi`, para reproduzir exatamente a mensagem e o `Retry-After`.
- **Concorrência no registro:** capturar `IntegrityError` da constraint única do email e devolver o mesmo 400.

## 4. Arquivos (todos em `backend-fastapi/`)

```
app/core/security.py          # hash/verify BCrypt, JWT (criar/validar), refresh token opaco, hash SHA-256
app/core/config.py            # + jwt_secret, jwt_expiration, jwt_refresh_expiration, google_client_id,
                              #   sendgrid_api_key, sendgrid_from, frontend_url, trust_proxy_headers
app/core/exceptions.py        # AppError (400), UnauthorizedError (401), TooManyRequests (429)
app/core/error_handlers.py    # handlers globais no formato {"error": ...}
app/core/rate_limit.py        # middleware de rate limit para /auth/*
app/schemas/auth.py           # Pydantic v2: Register/Login/Google/Refresh/Forgot/Reset + AuthResponse
app/repositories/user.py      # get_by_email, get_by_google_id, get_by_refresh_hash, get_by_reset_hash
app/services/auth.py          # regras do AuthService
app/services/google.py        # verificação do idToken (isolada para ser mockada nos testes)
app/services/email.py         # SendGrid via httpx (assíncrono)
app/messaging/audit.py        # AuditPublisher: interface + implementação no-op/log (ver decisão D3)
app/api/routes/auth.py        # as 6 rotas, tags e exemplos OpenAPI
app/api/deps.py               # get_current_user (Bearer JWT -> User)
app/main.py                   # registra router, handlers e middleware
.env.example                  # + novas variáveis (placeholders)
tests/test_auth_*.py          # ver seção 6
.github/workflows/backend-fastapi.yml   # CI (ver seção 7)
```

Dependências novas: `bcrypt`, `PyJWT`, `google-auth`, `email-validator` (para `EmailStr`).

Spring, frontend, worker e compose não são alterados.

## 5. Passos

1. Config e `core/security.py`, com testes unitários (hash, JWT, expiração, refresh).
2. Exceções e handlers globais, com teste do formato `{"error"}` e do 400 de validação.
3. Repositório de usuário e `register`/`login`, com testes de integração no Postgres real.
4. `refresh` e `get_current_user`.
5. `forgot-password` e `reset-password` (com `BackgroundTasks` e e-mail mockado).
6. `google` (verificador mockado).
7. Middleware de rate limit.
8. Revisão: `ruff`, `pytest`, conferir o `/docs` e atualizar o README.
9. Workflow de CI.
10. Teste de contrato contra o Spring (opcional, ver D5).

## 6. Testes

- **Unitários:** BCrypt (inclusive um hash `$2a$` gerado pelo Spring), JWT (válido, expirado, assinatura errada), hash SHA-256.
- **Integração (`httpx.AsyncClient` + Postgres de teste):** cada rota nos caminhos feliz e de erro da seção 2. Casos específicos: registro duplicado, login com email inexistente (mesmo erro de senha errada), refresh expirado limpa o token, reset invalida o refresh, Google com email não verificado, Google com `google_id` divergente, 11ª requisição em 60 s dá 429.
- **Dependência:** `get_current_user` com token válido, ausente, malformado, expirado e de usuário apagado.

## 7. CI

Workflow separado, só dispara com mudanças em `backend-fastapi/**`. Já existe `.github/workflows/ci.yml` para o resto do projeto, e eu não altero esse arquivo.
- Serviço Postgres 16, Python 3.11.
- `pip install -e ".[dev]"`, `ruff check`, `ruff format --check`, `alembic upgrade head`, `pytest`.
- Segredos de teste ficam como variáveis fixas no workflow, sem valores reais.

## 8. Decisões que preciso de você

| # | Pergunta | Recomendação |
|---|---|---|
| D1 | **401 vs 403 em rota protegida sem token válido.** O frontend ([lib/api.ts](../frontend/lib/api.ts)) só tenta o refresh quando recebe 401. O Spring, sem `AuthenticationEntryPoint` configurado, tende a devolver 403 nesse caso (não testei). | Devolver **401**, que é o correto e o que o frontend espera. É uma mudança em relação ao Spring, mas não quebra o frontend. |
| D2 | **Segredo do JWT.** Usar o mesmo do Spring mantém os tokens válidos entre os dois backends, mas exige compartilhar o segredo. | Segredo **novo**, só no `.env`. Quem trocar de backend faz login de novo. Como os bancos são separados, isso já acontece de qualquer forma. |
| D3 | **Eventos de auditoria Kafka** (`user.registered`, `user.login`). | Só uma interface `AuditPublisher` com implementação que loga. O producer real (`aiokafka`) entra junto com o resto da mensageria, no passo 5. O Spring já trata a publicação como best-effort. |
| D4 | **E-mail de reset**: SendGrid real ou só log em desenvolvimento. | SendGrid via `httpx`, e em dev (sem `SENDGRID_API_KEY`) só loga o link. |
| D5 | **Teste de contrato contra o Spring.** Rodar o mesmo script de requisições nos dois backends e comparar status e corpo. | Fazer como um script em `backend-fastapi/scripts/`, fora da CI, porque exige o Spring rodando. Boa peça de portfólio. |
| D6 | **Senhas com mais de 72 bytes.** BCrypt ignora o excedente. | Rejeitar com 400 de validação (máximo de 72 bytes), em vez de truncar em silêncio. É uma restrição nova; o Spring hoje aceita e ignora. |

## 9. Riscos

- **Formato de erro:** o frontend lê `error` e `fields`. Se algum handler escapar, o front mostra mensagem errada. Os testes de contrato cobrem isso.
- **Rate limit em memória:** vale por processo. Com mais de um worker ou instância o limite se multiplica. É igual ao Spring e vai documentado; Redis fica como evolução.
- **Segredos expostos no Spring e no compose** (chave do SendGrid, `jwt.secret`, senha do Postgres) continuam pendentes. Eu **não** copio nenhum deles para o FastAPI.
- **`google-auth` faz chamada de rede** para baixar as chaves públicas do Google. Nos testes fica mockado.
- **Registro e login em cima de `users` do FastAPI:** o banco é separado, então usuários do Spring não existem aqui até haver migração de dados (fora do escopo).

## 10. Critérios de pronto

- [ ] As 6 rotas respondem como o contrato da seção 2
- [ ] `get_current_user` pronto para os próximos passos
- [ ] `pytest` verde e `ruff` limpo
- [ ] CI verde no GitHub
- [ ] Nenhum segredo no código
- [ ] Spring e frontend intocados
- [ ] Decisão registrada no Obsidian (se o MCP voltar)
