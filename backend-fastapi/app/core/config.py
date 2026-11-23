from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração lida de variáveis de ambiente / .env. Sem defaults sensíveis."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "FitAI API"
    database_url: str  # postgresql+asyncpg://user:pass@host:port/db
    cors_allowed_origins: list[str] = ["http://localhost:3000"]

    # Autenticação. O segredo é obrigatório e não é o mesmo do Spring (D2).
    jwt_secret: str = Field(min_length=32)
    jwt_expiration: int = 86_400_000  # ms (24h), mesma unidade do Spring
    jwt_refresh_expiration: int = 604_800_000  # ms (7 dias)
    google_client_id: str = ""
    sendgrid_api_key: str = ""  # vazio = modo dev, só loga o link de reset (D4)
    sendgrid_from: str = ""
    frontend_url: str = "http://localhost:3000"
    # Só true atrás de proxy confiável que sobrescreve X-Forwarded-For.
    trust_proxy_headers: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
