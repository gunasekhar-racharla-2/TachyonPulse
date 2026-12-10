"""REST endpoints for differential profiling, regression detection, and HTML reports."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.dependencies import get_container
from app.core.container import AppContainer
from app.models.schemas import (
    ComparisonCreateRequest,
    ComparisonResultResponse,
    ComparisonSummaryResponse,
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
    request: ComparisonCreateRequest,
    container: AppContainer = Depends(get_container),
) -> ComparisonResultResponse:
    return await asyncio.to_thread(container.differential_profiler.compare_sessions, request)


@router.get(
    "",
    response_model=list[ComparisonSummaryResponse],
    summary="List persisted session comparison history",
)
async def list_comparisons(
    limit: int = Query(default=50, ge=1, le=200),
    container: AppContainer = Depends(get_container),
) -> list[ComparisonSummaryResponse]:
    return await asyncio.to_thread(container.repository.list_comparisons, limit=limit)


@router.get(
    "/{comparison_id}",
    response_model=ComparisonResultResponse,
    summary="Retrieve full comparison analysis by ID",
)
async def get_comparison(
    comparison_id: str,
    container: AppContainer = Depends(get_container),
) -> ComparisonResultResponse:
    return await asyncio.to_thread(container.repository.get_comparison, comparison_id)


@router.get(
    "/{comparison_id}/report",
    summary="Download standalone HTML differential profiling report",
)
async def download_comparison_report(
    comparison_id: str,
    container: AppContainer = Depends(get_container),
) -> Response:
    result = await asyncio.to_thread(container.repository.get_comparison, comparison_id)
    html_body = render_comparison_html_report(result)
    return Response(
        content=html_body,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="tachyonpulse-comparison-{comparison_id[:12]}.html"'
        },
    )
