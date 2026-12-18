"""REST endpoints for differential profiling, regression detection, and HTML reports."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.dependencies import (
    enforce_rate_limit,
    get_container,
    get_current_user,
    require_mutation_role,
    resolve_owner_scope,
)
from app.core.container import AppContainer
from app.models.schemas import (
    ComparisonCreateRequest,
    ComparisonResultResponse,
    ComparisonSummaryResponse,
    UserResponse,
    sanitize_resource_id,
)
from app.profiler.report_html import render_comparison_html_report

router = APIRouter(prefix="/comparisons", tags=["comparisons"])


@router.post(
    "",
    response_model=ComparisonResultResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Compare baseline and comparison profiling sessions",
)
async def create_comparison(
    raw_request: Request,
    request: ComparisonCreateRequest,
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ComparisonResultResponse:
    require_mutation_role(caller, allowed_roles=("operator", "admin"), operation="comparison creation")
    enforce_rate_limit(
        container,
        raw_request,
        bucket="profiling_exec",
        max_requests=container.settings.rate_limit_profiling_max,
        window_sec=container.settings.rate_limit_profiling_window_sec,
        actor=caller,
    )
    create_owner, filter_owner = resolve_owner_scope(caller, resource_label="comparisons")
    return await asyncio.to_thread(
        container.differential_profiler.compare_sessions,
        request,
        owner_id=create_owner,
        enforce_session_owner=filter_owner,
    )


@router.get(
    "",
    response_model=list[ComparisonSummaryResponse],
    summary="List persisted session comparison history",
)
async def list_comparisons(
    limit: int = Query(default=50, ge=1, le=200),
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> list[ComparisonSummaryResponse]:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="comparisons")
    return await asyncio.to_thread(
        container.repository.list_comparisons,
        limit=limit,
        owner_id=filter_owner,
    )


@router.get(
    "/{comparison_id}",
    response_model=ComparisonResultResponse,
    summary="Retrieve full comparison analysis by ID",
)
async def get_comparison(
    comparison_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> ComparisonResultResponse:
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="comparisons")
    return await asyncio.to_thread(
        container.repository.get_comparison,
        comparison_id,
        owner_id=filter_owner,
    )


@router.get(
    "/{comparison_id}/report",
    summary="Download standalone HTML differential profiling report",
)
async def download_comparison_report(
    raw_request: Request,
    comparison_id: str,
    include_all: bool = Query(default=False),
    caller: UserResponse = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> Response:
    enforce_rate_limit(
        container,
        raw_request,
        bucket="export_report",
        max_requests=container.settings.rate_limit_export_max,
        window_sec=container.settings.rate_limit_export_window_sec,
        actor=caller,
    )
    safe_id = sanitize_resource_id(comparison_id)
    _, filter_owner = resolve_owner_scope(caller, include_all=include_all, resource_label="comparisons")
    result = await asyncio.to_thread(
        container.repository.get_comparison,
        safe_id,
        owner_id=filter_owner,
    )
    html_body = render_comparison_html_report(result)
    return Response(
        content=html_body,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-comparison-{safe_id[:12]}.html"'
        },
    )
