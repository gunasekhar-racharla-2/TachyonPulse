"""Top-level API v1 router aggregator."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.routes import auth, comparisons, health, incidents, processes, profilers, sessions, ws

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(health.router)
api_router.include_router(processes.router)
api_router.include_router(profilers.router)
api_router.include_router(sessions.router)
api_router.include_router(comparisons.router)
api_router.include_router(incidents.router)
api_router.include_router(ws.router)
