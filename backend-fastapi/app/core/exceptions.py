"""Exceções de domínio. Os handlers globais as convertem em `{"error": "..."}`."""


class AppError(Exception):
    """Erro de negócio. Equivale ao IllegalArgumentException do Spring (400)."""

    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class UnauthorizedError(AppError):
    """401. O Spring devolve a mesma mensagem para todos os casos de credencial inválida."""

    status_code = 401

    def __init__(self, message: str = "Email ou senha incorretos."):
        super().__init__(message)


class TooManyRequestsError(AppError):
    """429 com `Retry-After` em segundos.

    O padrão (60 s) é o do rate limit de `/auth/*`; a cota de geração de treino usa 3600, como
    o `GlobalExceptionHandler` do Spring.
    """

    status_code = 429

    def __init__(
        self, message: str = "Muitas tentativas. Aguarde 1 minuto.", *, retry_after: int = 60
    ):
        super().__init__(message)
        self.retry_after = retry_after


class NotFoundError(AppError):
    """404. Equivale ao ResourceNotFoundException do Spring."""

    status_code = 404
