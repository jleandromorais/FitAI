from fastapi import APIRouter, BackgroundTasks, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.database import get_db
from app.messaging.audit import AuditPublisher, get_audit_publisher
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    ErrorResponse,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    LoginRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from app.services.auth import AuthService
from app.services.email import EmailService, get_email_service
from app.services.google import GoogleTokenVerifier, get_google_verifier

router = APIRouter(
    prefix="/auth",
    tags=["auth"],
    responses={
        400: {"model": ErrorResponse, "description": "Dados inválidos ou regra de negócio"},
        429: {"model": ErrorResponse, "description": "Limite de requisições excedido"},
    },
)


def get_auth_service(
    db: AsyncSession = Depends(get_db),
    audit: AuditPublisher = Depends(get_audit_publisher),
    email: EmailService = Depends(get_email_service),
    google: GoogleTokenVerifier = Depends(get_google_verifier),
) -> AuthService:
    return AuthService(db, audit, email, google)


@router.post("/register", response_model=AuthResponse, summary="Cria uma conta")
async def register(
    body: RegisterRequest, service: AuthService = Depends(get_auth_service)
) -> AuthResponse:
    return await service.register(body)


@router.post(
    "/login",
    response_model=AuthResponse,
    summary="Autentica com e-mail e senha",
    responses={401: {"model": ErrorResponse, "description": "Email ou senha incorretos."}},
)
async def login(
    body: LoginRequest, service: AuthService = Depends(get_auth_service)
) -> AuthResponse:
    return await service.login(body)


@router.post(
    "/google",
    response_model=AuthResponse,
    summary="Autentica (ou cria a conta) com um idToken do Google",
    responses={
        400: {"model": ErrorResponse, "description": "Token do Google inválido."},
        401: {"model": ErrorResponse, "description": "E-mail não verificado ou conta divergente"},
    },
)
async def google_login(
    body: GoogleAuthRequest, service: AuthService = Depends(get_auth_service)
) -> AuthResponse:
    return await service.login_with_google(body)


@router.post(
    "/refresh",
    response_model=AuthResponse,
    summary="Troca um refresh token por novos access e refresh tokens",
    responses={401: {"model": ErrorResponse, "description": "Refresh token inválido ou expirado"}},
)
async def refresh(
    body: RefreshRequest, service: AuthService = Depends(get_auth_service)
) -> AuthResponse:
    return await service.refresh(body)


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    summary="Solicita o link de redefinição de senha",
    description="Responde sempre igual, exista o e-mail ou não (não revela quais contas existem).",
)
async def forgot_password(
    body: ForgotPasswordRequest,
    background: BackgroundTasks,
    service: AuthService = Depends(get_auth_service),
) -> MessageResponse:
    await service.forgot_password(body, background)
    return MessageResponse(message="Se o email existir, enviaremos um link de redefinição.")


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="Redefine a senha com o token recebido por e-mail",
    description=(
        "Invalida o refresh token ativo e todos os access tokens já emitidos para o usuário "
        "(`token_version`)."
    ),
)
async def reset_password(
    body: ResetPasswordRequest, service: AuthService = Depends(get_auth_service)
) -> MessageResponse:
    await service.reset_password(body)
    return MessageResponse(message="Senha redefinida com sucesso.")


@router.post(
    "/logout",
    status_code=204,
    summary="Encerra a sessão (rota nova, não existe no Spring)",
    description=(
        "Exige o access token. Invalida todos os access tokens já emitidos para o usuário e "
        "apaga o refresh token. Como há um refresh por usuário, vale para todos os "
        "dispositivos. Responde 204 sem corpo."
    ),
    responses={401: {"model": ErrorResponse, "description": "Token ausente ou inválido"}},
)
async def logout(
    user: User = Depends(get_current_user), service: AuthService = Depends(get_auth_service)
) -> Response:
    await service.logout(user)
    return Response(status_code=204)
