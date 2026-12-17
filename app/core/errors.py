"""API errors and their handlers (guide 13: ``{"error": {"code", "message"}}``).

Handlers never include a stack trace, a request body or a value the caller sent.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.schemas import ErrorCode

logger = logging.getLogger("winnowbox.errors")

__all__ = ["ApiError", "install_error_handlers"]


class ApiError(Exception):
    """An error with a status, a closed-list code and a short message for the client."""

    status_code: int
    code: ErrorCode
    message: str
    headers: dict[str, str]

    def __init__(
        self, status_code: int, code: ErrorCode, message: str, *, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = dict(headers or {})


def _response(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status, headers=headers)


def _code_for_status(status: int) -> ErrorCode:
    if status == 401:
        return "unauthorized"
    if status in (404, 405):
        return "not_found"
    if status == 429:
        return "rate_limited"
    if status >= 500:
        return "internal_error"
    return "validation_error"


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return _response(exc.status_code, exc.code, exc.message, exc.headers)


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    # Only the location and the kind of each problem: never the input value.
    parts = [f"{'.'.join(str(p) for p in e['loc'])} ({e['type']})" for e in exc.errors()[:5]]
    logger.warning("validation error on %s: %s", request.url.path, "; ".join(parts))  # locations only, no values
    return _response(422, "validation_error", "Invalid request: " + "; ".join(parts))


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code = _code_for_status(exc.status_code)
    message = "Not found" if code == "not_found" else "Request refused" if exc.status_code < 500 else "Server error"
    return _response(exc.status_code, code, message, dict(exc.headers) if exc.headers else None)


async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled error: %s", type(exc).__name__)  # the type only; messages may hold data
    return _response(500, "internal_error", "Something went wrong")


def install_error_handlers(app: FastAPI) -> None:
    """Register the handlers: ``ApiError``, validation (422), HTTP errors and anything unhandled (500)."""
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(Exception, _unhandled)
