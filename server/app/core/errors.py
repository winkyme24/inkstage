import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.responses import JSONResponse

from app.core.config import Settings
from app.core.i18n import resolve_locale, translate

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        code: str,
        status: int,
        params: dict[str, object] | None = None,
        *,
        message_suffixes: tuple[str, ...] = (),
    ) -> None:
        # Params must contain only safe metadata, never creative content.
        super().__init__(code)
        self.code = code
        self.status = status
        self.params = params or {}
        self.message_suffixes = message_suffixes


def error_message(
    request: Request, code: str, params: dict[str, object] | None = None
) -> str:
    settings: Settings = request.app.state.settings
    messages: dict[str, dict[str, str]] = request.app.state.messages
    locale = getattr(request.state, "locale", None) or resolve_locale(
        request.headers.get("accept-language"), settings
    )
    return translate(messages, code, locale, params or {})


def error_response(request: Request, error: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=error.status,
        content={
            "error": {
                "code": error.code,
                "message": " ".join(
                    error_message(request, key, error.params)
                    for key in (error.code, *error.message_suffixes)
                ),
                "params": error.params,
            }
        },
    )


async def app_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    return error_response(request, exc)


async def validation_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    fields = [
        {
            "field": ".".join(str(part) for part in error["loc"])
            .encode("utf-8", errors="replace")
            .decode("utf-8"),
            "type": error["type"],
        }
        for error in exc.errors()
    ]
    return error_response(
        request, AppError("validation_failed", 422, {"errors": fields})
    )


async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Never use the raw path, str(exc), or exc_info: all may contain user input.
    route = request.scope.get("route")
    template = getattr(route, "path", "<unmatched>")
    logger.error("Unhandled exception class=%s route=%s", type(exc).__name__, template)
    return error_response(request, AppError("internal_error", 500))


async def http_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    code = {
        404: "not_found",
        405: "method_not_allowed",
    }.get(exc.status_code, "http_error")
    response = error_response(request, AppError(code, exc.status_code))
    if exc.headers:
        response.headers.update(exc.headers)
    return response


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, validation_handler)
    app.add_exception_handler(HTTPException, http_error_handler)
    # Handle before ServerErrorMiddleware, which otherwise re-raises errors to
    # the ASGI server and may log exception text containing user content.
    app.add_middleware(
        ExceptionMiddleware, handlers={Exception: internal_error_handler}
    )
