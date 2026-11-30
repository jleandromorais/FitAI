"""Rate limit por IP para `/auth/*`: 10 requisições por 60 s, em memória.

Reproduz o `RateLimitFilter` do Spring (mensagem e `Retry-After` incluídos). O estado vale por
processo: com vários workers o limite efetivo se multiplica (Redis seria a evolução).
Middleware ASGI puro (não BaseHTTPMiddleware) para não bufferizar as respostas.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import get_settings

MAX_REQUESTS = 10
WINDOW_SECONDS = 60
CLEANUP_INTERVAL_SECONDS = 300
PROTECTED_PREFIX = "/auth/"


@dataclass
class _Bucket:
    count: int
    window_start: float


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self.buckets: dict[str, _Bucket] = {}
        self._last_cleanup = clock()

    def reset(self) -> None:
        self.buckets.clear()
        self._last_cleanup = self.clock()

    def hit(self, ip: str) -> bool:
        """Registra uma requisição. True = dentro do limite; False = bloquear (429)."""
        now = self.clock()
        self._cleanup(now)
        bucket = self.buckets.get(ip)
        if bucket is None or now - bucket.window_start >= WINDOW_SECONDS:
            bucket = self.buckets[ip] = _Bucket(1, now)
        else:
            bucket.count += 1
        return bucket.count <= MAX_REQUESTS

    def _cleanup(self, now: float) -> None:
        # Evita crescimento ilimitado: remove janelas já expiradas de tempos em tempos.
        if now - self._last_cleanup >= CLEANUP_INTERVAL_SECONDS:
            self._last_cleanup = now
            self.buckets = {
                ip: b for ip, b in self.buckets.items() if now - b.window_start < WINDOW_SECONDS
            }


limiter = RateLimiter()

_BODY = json.dumps({"error": "Muitas tentativas. Aguarde 1 minuto."}).encode()


def client_ip(scope: Scope) -> str:
    """IP da conexão TCP; X-Forwarded-For (último valor) só com TRUST_PROXY_HEADERS=true.

    O cliente controla o header, então só é seguro atrás de um proxy confiável que o
    sobrescreva.
    """
    if get_settings().trust_proxy_headers:
        for name, value in scope["headers"]:
            if name == b"x-forwarded-for":
                forwarded = value.decode("latin-1").strip()
                if forwarded:
                    return forwarded.split(",")[-1].strip()
    client = scope.get("client")
    return client[0] if client else "unknown"


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith(PROTECTED_PREFIX):
            await self.app(scope, receive, send)
            return

        if limiter.hit(client_ip(scope)):
            await self.app(scope, receive, send)
            return

        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(_BODY)).encode()),
                    (b"retry-after", str(WINDOW_SECONDS).encode()),
                ],
            }
        )
        await send({"type": "http.response.body", "body": _BODY})
