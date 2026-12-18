"""FastAPI application factory, ASGI body-size/correlation guards, and entry point."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.router import api_router
from app.api.routes.health import get_health
from app.core.audit import reset_request_id, set_request_id
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.lifespan import app_lifespan
from app.core.logging import configure_logging
from app.models.schemas import HealthResponse


class _RequestBodyTooLarge(Exception):
    """Internal control-flow signal raised when streamed request bytes exceed the cap."""


class RequestBodyLimitMiddleware:
    """Pure ASGI middleware bounding HTTP request payloads across Content-Length and chunked streams."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max(4096, int(max_body_bytes))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Fast-path header check when Content-Length is supplied.
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    if int(value.decode("ascii")) > self.max_body_bytes:
                        await self._send_413(send)
                        return
                except ValueError:
                    pass

        received_bytes = 0
        exceeded = False
        response_started = False

        async def guarded_receive() -> Message:
            nonlocal received_bytes, exceeded
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                received_bytes += len(body)
                if received_bytes > self.max_body_bytes:
                    exceeded = True
                    raise _RequestBodyTooLarge()
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if exceeded and not response_started:
                # Swallow downstream FastAPI 400 body-parse error triggered by abrupt stream abort.
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, guarded_receive, tracked_send)
        except _RequestBodyTooLarge:
            pass
        if exceeded and not response_started:
            await self._send_413(send)

    async def _send_413(self, send: Send) -> None:
        payload: dict[str, Any] = {
            "error": {
                "code": "payload_too_large",
                "message": f"Request body exceeds maximum allowed size ({self.max_body_bytes} bytes).",
                "details": {"max_request_body_bytes": self.max_body_bytes},
            }
        }
        body = json.dumps(payload).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    resolved_settings.validate_security_configuration()
    configure_logging(resolved_settings.log_level)

    app = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        description="Zero-Overhead Production Async & Thread Profiler Backend API",
        lifespan=app_lifespan,
    )
    app.state.settings = resolved_settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def attach_request_correlation_id(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        raw_req_id = request.headers.get("x-request-id")
        req_id = (
            raw_req_id.strip()[:64]
            if raw_req_id and raw_req_id.strip()
            else uuid.uuid4().hex[:16]
        )
        token = set_request_id(req_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            return response
        finally:
            reset_request_id(token)

    app.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=resolved_settings.max_request_body_bytes,
    )

    register_exception_handlers(app)
    app.include_router(api_router)
    app.add_api_route("/health", get_health, methods=["GET"], response_model=HealthResponse, tags=["health"])
    return app


app = create_app()
