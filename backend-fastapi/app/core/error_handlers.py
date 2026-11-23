"""Handlers globais: todo erro sai no formato `{"error": "..."}` como no Spring."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import AppError, TooManyRequestsError

log = logging.getLogger(__name__)


def _field_name(loc: tuple) -> str:
    # loc[0] diz onde está o erro (body, query, path); só o nome do campo interessa.
    if loc and loc[0] in ("body", "query", "path"):
        loc = loc[1:]
    parts = [str(p) for p in loc]
    return ".".join(parts) if parts else "body"


def _clean_message(msg: str) -> str:
    return msg.removeprefix("Value error, ")


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    log.warning("Erro de negócio (%s): %s", exc.status_code, exc.message)
    headers = {}
    if isinstance(exc, TooManyRequestsError):
        headers["Retry-After"] = str(exc.retry_after)
    return JSONResponse({"error": exc.message}, status_code=exc.status_code, headers=headers)


async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    errors = exc.errors()
    # JSON malformado: o Spring responde com mensagem própria, sem "fields".
    if any(e["type"] == "json_invalid" for e in errors):
        return JSONResponse({"error": "Corpo da requisição inválido."}, status_code=400)
    fields: dict[str, str] = {}
    for e in errors:
        fields.setdefault(_field_name(e["loc"]), _clean_message(e["msg"]))
    log.warning("Validação falhou: campos=%s", list(fields))
    return JSONResponse({"error": "Dados inválidos.", "fields": fields}, status_code=400)


async def http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        {"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers
    )


async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    log.error("Erro interno não tratado", exc_info=exc)
    return JSONResponse({"error": "Erro interno. Tente novamente mais tarde."}, status_code=500)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
