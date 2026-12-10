"""FastAPI dependency providers."""

from __future__ import annotations

from fastapi import Request

from app.core.container import AppContainer


def get_container(request: Request) -> AppContainer:
    """Return the active AppContainer attached to FastAPI app state."""
    return request.app.state.container
