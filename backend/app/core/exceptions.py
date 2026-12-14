"""Application exception type and JSON error handlers.

Same error body as DataMondo's API, so the frontend reads errors the same way:
``{"error": {"code", "message", "request_id"}}``.
"""

from __future__ import annotations

import logging
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class AppException(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def error_response(request: Request, code: str, message: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(request, "VALIDATION_ERROR", "The request is invalid.", 422)

    @app.exception_handler(AppException)
    async def app_error(request: Request, exc: AppException) -> JSONResponse:
        return error_response(request, exc.code, exc.message, exc.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        try:
            message = HTTPStatus(exc.status_code).phrase
        except ValueError:
            message = "Request failed."
        if isinstance(exc.detail, str) and exc.status_code < 500:
            message = exc.detail
        return error_response(request, f"HTTP_{exc.status_code}", message, exc.status_code)

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled application exception",
            extra={
                "request_id": getattr(request.state, "request_id", "unknown"),
                "exception_type": type(exc).__name__,
            },
        )
        return error_response(
            request, "INTERNAL_SERVER_ERROR", "An unexpected error occurred.", 500
        )
