"""Domain exceptions and FastAPI error handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class TachyonError(Exception):
    """Base error for TachyonPulse backend operations."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "tachyon_internal_error"

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        error_code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code
        self.details = details or {}


class InvalidPidError(TachyonError):
    status_code = status.HTTP_400_BAD_REQUEST
    error_code = "invalid_pid"


class ProcessNotFoundError(TachyonError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "process_not_found"


class ProcessAccessDeniedError(TachyonError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "process_access_denied"


class UnsupportedAttachmentError(TachyonError):
    status_code = status.HTTP_501_NOT_IMPLEMENTED
    error_code = "unsupported_external_attachment"


class ResourceNotFoundError(TachyonError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "resource_not_found"


class StorageError(TachyonError):
    status_code = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code = "storage_error"


class ProfilerValidationError(TachyonError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "profiler_validation_error"


class AuthenticationError(TachyonError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "authentication_required"


class AuthorizationError(TachyonError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "authorization_denied"


class ConflictError(TachyonError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "conflict_error"


class QuotaExceededError(TachyonError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "quota_exceeded"


class RateLimitExceededError(TachyonError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    error_code = "rate_limit_exceeded"


class PayloadTooLargeError(TachyonError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    error_code = "payload_too_large"


def register_exception_handlers(app: FastAPI) -> None:
    """Attach structured exception handlers to the FastAPI instance."""

    @app.exception_handler(TachyonError)
    async def handle_tachyon_error(request: Request, exc: TachyonError) -> JSONResponse:
        logger.warning(
            "Domain error on %s %s: %s",
            request.method,
            request.url.path,
            exc.message,
            extra={"error_code": exc.error_code, "details": exc.details},
        )
        headers: dict[str, str] | None = None
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            headers = {"WWW-Authenticate": "Bearer"}
        elif exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            retry_after = exc.details.get("retry_after_seconds")
            if isinstance(retry_after, (int, float)) and retry_after > 0:
                headers = {"Retry-After": str(int(retry_after))}
        return JSONResponse(
            status_code=exc.status_code,
            headers=headers,
            content={
                "error": {
                    "code": exc.error_code,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "error": {
                    "code": "request_validation_error",
                    "message": "Invalid request parameters or payload.",
                    "details": {"errors": jsonable_encoder(exc.errors())},
                }
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "Unhandled exception on %s %s",
            request.method,
            request.url.path,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": {
                    "code": "internal_server_error",
                    "message": "An unexpected internal error occurred.",
                    "details": {"type": type(exc).__name__},
                }
            },
        )
