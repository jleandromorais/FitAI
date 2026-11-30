"""Regras de autenticação. Equivale ao `AuthService` do Spring."""

import logging
from datetime import timedelta

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.exceptions import AppError, UnauthorizedError
from app.messaging.audit import AuditPublisher
from app.models.user import User
from app.repositories.user import UserRepository
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    GoogleAuthRequest,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
)
from app.services.email import EmailService
from app.services.google import GoogleTokenVerifier

log = logging.getLogger(__name__)


def _bump_token_version(user: User) -> None:
    """Incremento atômico no UPDATE (`token_version = token_version + 1`), sem corrida entre
    duas requisições. O atributo fica expirado depois do flush; não é lido de novo aqui."""
    user.token_version = User.token_version + 1  # type: ignore[assignment]


class AuthService:
    def __init__(
        self,
        db: AsyncSession,
        audit: AuditPublisher,
        email: EmailService,
        google: GoogleTokenVerifier,
    ):
        self.db = db
        self.google = google
        self.email = email
        self.users = UserRepository(db)
        self.audit = audit

    async def register(self, req: RegisterRequest) -> AuthResponse:
        log.info("Tentativa de registro: email=%s", req.email)
        if await self.users.get_by_email(req.email):
            log.warning("Registro recusado, email já cadastrado: %s", req.email)
            raise AppError("Email já cadastrado.")

        user = User(name=req.name, email=req.email, password=security.hash_password(req.password))
        try:
            await self.users.add(user)
        except IntegrityError:
            # Duas requisições concorrentes podem passar na checagem acima;
            # a constraint única do banco é a garantia real.
            await self.db.rollback()
            log.warning("Registro recusado, corrida na constraint única: email=%s", req.email)
            raise AppError("Email já cadastrado.") from None

        response = await self._build_auth_response(user)
        await self.audit.publish("user.registered", user.email, {})
        return response

    async def login(self, req: LoginRequest) -> AuthResponse:
        log.info("Tentativa de login: email=%s", req.email)
        user = await self.users.get_by_email(req.email)

        # Sempre roda o BCrypt, contra um hash descartável quando o e-mail não existe
        # ou a conta é Google-only, para o tempo de resposta não revelar quais e-mails existem.
        hash_to_check = user.password if user and user.password else security.dummy_password_hash()
        matches = security.verify_password(req.password, hash_to_check)

        if user is None or not matches:
            log.warning("Login falhou: email=%s", req.email)
            raise UnauthorizedError()

        response = await self._build_auth_response(user)
        await self.audit.publish("user.login", user.email, {"method": "password"})
        return response

    async def login_with_google(self, req: GoogleAuthRequest) -> AuthResponse:
        log.info("Tentativa de login via Google")
        claims = await self.google.verify(req.idToken)

        # E-mail não verificado no Google não prova posse; sem isso alguém poderia
        # se autenticar como dono de uma conta já existente aqui.
        if claims.get("email_verified") is not True:
            log.warning("Login Google recusado, e-mail não verificado: %s", claims.get("email"))
            raise UnauthorizedError()

        google_id, email = claims.get("sub"), claims.get("email")
        if not google_id or not email:
            raise AppError("Token do Google inválido.")
        name = claims.get("name") or email.split("@")[0]

        user = await self.users.get_by_google_id(google_id) or await self.users.get_by_email(email)
        if user is None:
            log.info("Novo usuário via Google: email=%s", email)
            user = User(name=name, email=email, google_id=google_id)
            try:
                await self.users.add(user)
            except IntegrityError:
                await self.db.rollback()
                raise AppError("Dados inválidos.") from None
        elif user.google_id is None:
            user.google_id = google_id
        elif user.google_id != google_id:
            # Conta achada por e-mail já vinculada a outro googleId: não confiar.
            log.warning("Login Google recusado, googleId divergente: email=%s", email)
            raise UnauthorizedError()

        response = await self._build_auth_response(user)
        await self.audit.publish("user.login", user.email, {"method": "google"})
        return response

    async def refresh(self, req: RefreshRequest) -> AuthResponse:
        user = await self.users.get_by_refresh_hash(security.hash_token(req.refreshToken))
        if user is None:
            log.warning("Refresh falhou, token não encontrado")
            raise UnauthorizedError()

        expiry = user.refresh_token_expiry
        if expiry is None or security.utcnow() > expiry:
            log.warning("Refresh falhou, token expirado: email=%s", user.email)
            user.refresh_token = None
            user.refresh_token_expiry = None
            await self.db.commit()
            raise UnauthorizedError()

        log.info("Refresh token renovado: email=%s", user.email)
        return await self._build_auth_response(user)

    async def forgot_password(
        self, req: ForgotPasswordRequest, background: BackgroundTasks
    ) -> None:
        """Sempre retorna normalmente, exista o e-mail ou não (evita enumerar contas)."""
        log.info("Solicitação de reset de senha: email=%s", req.email)
        user = await self.users.get_by_email(req.email)
        if user is None:
            log.warning("Reset solicitado para email não cadastrado: %s", req.email)
            return
        if user.google_id is not None and user.password is None:
            log.info("Reset ignorado, conta Google sem senha: email=%s", user.email)
            return

        token = security.generate_opaque_token()
        user.reset_token = security.hash_token(token)  # só o hash é persistido
        user.reset_token_expiry = security.utcnow() + timedelta(minutes=30)
        await self.db.commit()
        # Em segundo plano: mantém o tempo de resposta parecido com o ramo "não existe".
        background.add_task(self.email.send_password_reset, user.email, token)

    async def reset_password(self, req: ResetPasswordRequest) -> None:
        user = await self.users.get_by_reset_hash(security.hash_token(req.token))
        if user is None:
            log.warning("Reset falhou, token não encontrado")
            raise AppError("Token inválido.")

        expiry = user.reset_token_expiry
        if expiry is None or security.utcnow() > expiry:
            log.warning("Reset falhou, token expirado: email=%s", user.email)
            user.reset_token = None
            user.reset_token_expiry = None
            await self.db.commit()
            raise AppError("Token expirado. Solicite um novo link.")

        user.password = security.hash_password(req.newPassword)
        user.reset_token = None
        user.reset_token_expiry = None
        # Invalida a sessão ativa: se a senha foi resetada por suspeita de conta
        # comprometida, o refresh token antigo não pode continuar válido.
        user.refresh_token = None
        user.refresh_token_expiry = None
        # E também os access tokens já emitidos (M3; o Spring só invalida o refresh).
        _bump_token_version(user)
        await self.db.commit()
        log.info("Senha redefinida com sucesso: email=%s", user.email)

    async def logout(self, user: User) -> None:
        """Encerra todas as sessões do usuário: access tokens (via `ver`) e o refresh token.

        Rota nova em relação ao Spring (M3). Como há um único refresh por usuário, o logout
        vale para todos os dispositivos.
        """
        user.refresh_token = None
        user.refresh_token_expiry = None
        _bump_token_version(user)
        await self.db.commit()
        log.info("Logout: email=%s", user.email)

    async def _build_auth_response(self, user: User) -> AuthResponse:
        """Emite access + refresh. Só o hash do refresh vai para o banco."""
        access = security.create_access_token(user.email, user.token_version)
        refresh = security.generate_opaque_token()
        user.refresh_token = security.hash_token(refresh)
        user.refresh_token_expiry = security.refresh_token_expiry()
        await self.db.commit()
        return AuthResponse(token=access, refreshToken=refresh, name=user.name, email=user.email)
