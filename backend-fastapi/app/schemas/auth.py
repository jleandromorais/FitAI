"""Schemas de /auth. Nomes de campos idênticos aos DTOs do Spring (camelCase na API)."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from app.core.security import BCRYPT_MAX_BYTES


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("não pode estar em branco")
    return value


def _password_limit(value: str) -> str:
    # BCrypt ignora tudo após 72 bytes; rejeitar evita senha "truncada" silenciosa (D6).
    if len(value.encode("utf-8")) > BCRYPT_MAX_BYTES:
        raise ValueError(f"deve ter no máximo {BCRYPT_MAX_BYTES} bytes")
    return value


NotBlank = Annotated[str, AfterValidator(_not_blank)]
NewPassword = Annotated[str, Field(min_length=6), AfterValidator(_password_limit)]


class RegisterRequest(BaseModel):
    name: NotBlank
    email: EmailStr
    password: NewPassword

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Maria Silva",
                "email": "maria@exemplo.com",
                "password": "s3nha-forte",
            }
        }
    )


class LoginRequest(BaseModel):
    email: EmailStr
    password: NotBlank

    model_config = ConfigDict(
        json_schema_extra={"example": {"email": "maria@exemplo.com", "password": "s3nha-forte"}}
    )


class GoogleAuthRequest(BaseModel):
    idToken: NotBlank  # noqa: N815 - nome do contrato HTTP

    model_config = ConfigDict(json_schema_extra={"example": {"idToken": "eyJhbGciOi..."}})


class RefreshRequest(BaseModel):
    refreshToken: NotBlank  # noqa: N815

    model_config = ConfigDict(json_schema_extra={"example": {"refreshToken": "q1w2e3..."}})


class ForgotPasswordRequest(BaseModel):
    email: EmailStr

    model_config = ConfigDict(json_schema_extra={"example": {"email": "maria@exemplo.com"}})


class ResetPasswordRequest(BaseModel):
    token: NotBlank
    newPassword: NewPassword  # noqa: N815

    model_config = ConfigDict(
        json_schema_extra={"example": {"token": "abc123...", "newPassword": "nova-s3nha"}}
    )


class AuthResponse(BaseModel):
    token: str
    refreshToken: str  # noqa: N815
    name: str
    email: str

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "token": "eyJhbGciOi...",
                "refreshToken": "q1w2e3...",
                "name": "Maria Silva",
                "email": "maria@exemplo.com",
            }
        }
    )


class MessageResponse(BaseModel):
    message: str


class ErrorResponse(BaseModel):
    error: str
    fields: dict[str, str] | None = None
