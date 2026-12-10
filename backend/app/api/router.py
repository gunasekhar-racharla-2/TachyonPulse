"""Top-level API v1 router aggregator."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import health, processes, profilers, sessions

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(processes.router)
api_router.include_router(profilers.router)
api_router.include_router(sessions.router)
