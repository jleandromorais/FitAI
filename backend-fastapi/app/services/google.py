"""Verificação do idToken do Google. Isolada em um objeto para ser mockada nos testes."""

import asyncio
import logging
from typing import Any

from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

from app.core.config import get_settings
from app.core.exceptions import AppError

log = logging.getLogger(__name__)

INVALID_MSG = "Token do Google inválido."


class GoogleTokenVerifier:
    async def verify(self, token: str) -> dict[str, Any]:
        """Devolve os claims se o token for válido para o nosso client id; senão AppError (400).

        `google-auth` é síncrono e baixa as chaves públicas do Google (rede), então roda
        numa thread. O detalhe do erro fica só no log, nunca vai ao cliente.
        """
        client_id = get_settings().google_client_id
        if not client_id:
            # Sem audience o google-auth pularia a checagem do destinatário do token.
            log.error("GOOGLE_CLIENT_ID não configurado; login Google recusado")
            raise AppError(INVALID_MSG)
        try:
            return await asyncio.to_thread(
                id_token.verify_oauth2_token, token, google_requests.Request(), client_id
            )
        except Exception as exc:  # noqa: BLE001 - qualquer falha = token inválido
            log.warning("Falha ao validar token do Google: %s", exc)
            raise AppError(INVALID_MSG) from None


def get_google_verifier() -> GoogleTokenVerifier:
    return GoogleTokenVerifier()
