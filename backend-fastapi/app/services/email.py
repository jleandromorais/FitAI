"""Envio de e-mail via API HTTPS da SendGrid (D4). Sem chave configurada, só loga o link."""

import logging

import httpx

from app.core.config import get_settings

log = logging.getLogger(__name__)

SENDGRID_ENDPOINT = "https://api.sendgrid.com/v3/mail/send"


class EmailService:
    async def send_password_reset(self, to: str, token: str) -> None:
        """Nunca levanta: roda em background e uma falha de e-mail não pode virar 500."""
        settings = get_settings()
        link = f"{settings.frontend_url}/reset-senha?token={token}"
        text = (
            "Recebemos uma solicitação para redefinir sua senha.\n\n"
            "Clique no link abaixo para escolher uma nova senha (válido por 30 minutos):\n"
            f"{link}\n\n"
            "Se você não solicitou isso, pode ignorar este e-mail.\n"
        )

        if not settings.sendgrid_api_key:
            # Modo dev: sem provedor configurado, o link aparece só no log do servidor.
            log.warning(
                "SENDGRID_API_KEY ausente; e-mail de reset NÃO enviado. to=%s link=%s", to, link
            )
            return

        payload = {
            "personalizations": [{"to": [{"email": to}]}],
            "from": {"email": settings.sendgrid_from},
            "subject": "Redefinição de senha — FitAI",
            "content": [{"type": "text/plain", "value": text}],
        }
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    SENDGRID_ENDPOINT,
                    json=payload,
                    headers={"Authorization": f"Bearer {settings.sendgrid_api_key}"},
                )
            if response.status_code >= 300:
                log.error(
                    "SendGrid recusou o envio do e-mail de reset (status %s): %s",
                    response.status_code,
                    response.text,
                )
                return
            log.info("E-mail de reset de senha enviado via SendGrid: to=%s", to)
        except Exception as exc:  # noqa: BLE001 - background task: log e segue
            log.error("Falha ao enviar e-mail de reset via SendGrid: to=%s erro=%s", to, exc)


def get_email_service() -> EmailService:
    return EmailService()
