"""FastAPI application factory and ASGI entry point for TachyonPulse."""

from __future__ import annotations

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.api.routes.health import get_health
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.lifespan import app_lifespan
from app.core.logging import configure_logging
from app.models.schemas import HealthResponse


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

    max_body_bytes = resolved_settings.max_request_body_bytes

    @app.middleware("http")
    async def enforce_request_size_limit(request: Request, call_next):  # type: ignore[no-untyped-def]
        content_len = request.headers.get("content-length")
        if content_len is not None:
            try:
                if int(content_len) > max_body_bytes:
                    return JSONResponse(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        content={
                            "error": {
                                "code": "payload_too_large",
                                "message": f"Request body exceeds maximum allowed size ({max_body_bytes} bytes).",
                                "details": {"max_request_body_bytes": max_body_bytes},
                            }
                        },
                    )
            except ValueError:
                pass
        return await call_next(request)

    register_exception_handlers(app)
    app.include_router(api_router)
    app.add_api_route("/health", get_health, methods=["GET"], response_model=HealthResponse, tags=["health"])
    return app


app = create_app()
