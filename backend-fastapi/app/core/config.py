import re
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

JWT_SECRET_MIN_BYTES = 32

_ASYNC_SCHEME = "postgresql+asyncpg"
# Railway e outros provedores entregam `postgresql://` (às vezes `postgres://`); o engine async
# precisa do driver explícito no esquema.
_SYNC_SCHEMES = ("postgres", "postgresql")


def normalize_database_url(url: str) -> str:
    """Troca só o esquema por `postgresql+asyncpg://`; o resto da URL fica intacto.

    O erro nunca repete a URL (ela traz a senha): cita só o esquema recebido.
    """
    url = url.strip()
    scheme, sep, rest = url.partition("://")
    if not sep:
        raise ValueError("DATABASE_URL inválida: esperado postgresql+asyncpg://...")
    if scheme == _ASYNC_SCHEME:
        return url
    if scheme in _SYNC_SCHEMES:
        return f"{_ASYNC_SCHEME}://{rest}"
    # Só cita o esquema se ele tiver cara de esquema (letras, dígitos, + . -): uma URL torta
    # como `usuario:senha://...` não pode ecoar a senha.
    shown = f" ({scheme[:30]!r})" if re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*", scheme) else ""
    raise ValueError(
        f"DATABASE_URL com esquema não suportado{shown}: use postgresql+asyncpg://, "
        "postgresql:// ou postgres://"
    )


class Settings(BaseSettings):
    """Configuração lida de variáveis de ambiente / .env. Sem defaults sensíveis."""

    # hide_input_in_errors: sem isso o erro de validação no boot repete o valor recusado
    # (um JWT_SECRET curto, ou o dict inteiro com DATABASE_URL e chaves) no log.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_name: str = "FitAI API"
    # `production` exige SendGrid; o link de reset completo só vai para o log quando
    # `development` é definido explicitamente (veja `log_full_reset_link`).
    app_env: Literal["development", "test", "production"] = "development"
    database_url: str  # postgresql+asyncpg://user:pass@host:port/db
    cors_allowed_origins: list[str] = ["http://localhost:3000"]

    # Autenticação. O segredo é obrigatório e não é o mesmo do Spring (D2).
    jwt_secret: str
    jwt_expiration: int = 86_400_000  # ms (24h), mesma unidade do Spring
    jwt_refresh_expiration: int = 604_800_000  # ms (7 dias)
    google_client_id: str = ""
    sendgrid_api_key: str = ""  # vazio = sem envio, só loga o link (mascarado fora de dev)
    sendgrid_from: str = ""
    frontend_url: str = "http://localhost:3000"
    # Só true atrás de proxy confiável que sobrescreve X-Forwarded-For.
    trust_proxy_headers: bool = False

    # Kafka (passo 5). Tudo opcional: sem bootstrap servers a app sobe sem broker, o pedido de
    # geração vira FAILED na hora (D18) e a auditoria só loga. SASL/SSL (PLAIN) só é usado
    # quando usuário e senha vêm preenchidos, como no worker Node; local é texto puro.
    kafka_bootstrap_servers: str = ""
    kafka_sasl_username: str = ""
    kafka_sasl_password: str = ""
    # Nomes iguais aos do Spring (application.properties) para os dois backends serem
    # intercambiáveis diante do mesmo worker.
    kafka_audit_topic: str = "fitai.audit-events"
    kafka_workout_gen_requested_topic: str = "fitai.workout-generation-requested"
    kafka_workout_gen_result_topic: str = "fitai.workout-generation-result"
    kafka_workout_gen_consumer_group: str = "fitai-backend-workout-results"

    @field_validator("database_url")
    @classmethod
    def _database_url_uses_asyncpg(cls, value: str) -> str:
        return normalize_database_url(value)

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_secret_is_real(cls, value: str) -> str:
        # O placeholder do .env.example ("CHANGE_ME...") tem mais de 32 caracteres e passaria
        # num simples min_length; recusar explicitamente evita subir com um segredo público.
        if value.strip().upper().startswith("CHANGE"):
            raise ValueError(
                "JWT_SECRET ainda é o placeholder do .env.example. Gere um valor aleatório com: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if len(value.encode("utf-8")) < JWT_SECRET_MIN_BYTES:
            raise ValueError(f"JWT_SECRET precisa ter pelo menos {JWT_SECRET_MIN_BYTES} bytes")
        return value

    @model_validator(mode="after")
    def _production_requires_sendgrid(self) -> "Settings":
        # Sem SendGrid o link de reset só iria para o log; em produção isso é vazamento e o
        # usuário nunca receberia o e-mail. Melhor a app não subir.
        if self.app_env == "production" and not self.sendgrid_api_key.strip():
            raise ValueError("APP_ENV=production exige SENDGRID_API_KEY preenchida")
        return self

    @property
    def kafka_enabled(self) -> bool:
        return bool(self.kafka_bootstrap_servers.strip())

    @property
    def log_full_reset_link(self) -> bool:
        """True só com `APP_ENV=development` definido de propósito (variável ou .env).

        O padrão também é `development`, mas um deploy que esqueça `APP_ENV` não deve
        escrever o token de reset no log; por isso o valor implícito não conta.
        """
        return self.app_env == "development" and "app_env" in self.model_fields_set


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
