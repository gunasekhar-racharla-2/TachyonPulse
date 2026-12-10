"""Benchmark ASGI applications for baseline vs. TachyonPulse-attached overhead."""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI

from app.core.config import Settings
from app.main import create_app


def _bench_work_payload(iterations: int | None = None) -> dict[str, int]:
    iters = iterations if iterations is not None else int(
        os.environ.get("TACHYON_BENCH_WORK_ITERS", "12000")
    )
    acc = 0
    for i in range(iters):
        acc += (i * i) % 97
    return {"iterations": iters, "checksum": acc}


def create_benchmark_app() -> FastAPI:
    """Build either a plain FastAPI baseline or full TachyonPulse-enabled app."""
    mode = os.environ.get("TACHYON_BENCH_MODE", "baseline")
    if mode == "baseline":
        app = FastAPI(title="TachyonPulse Benchmark Baseline")

        @app.get("/health")
        async def bench_health() -> dict[str, str]:
            return {"status": "ok"}

        @app.get("/bench/work")
        async def bench_work() -> dict[str, int]:
            await asyncio.sleep(0)
            return _bench_work_payload()

        return app

    bench_dir = os.environ.get("TACHYON_BENCH_DIR") or tempfile.gettempdir()
    db_path = str(Path(bench_dir) / "bench_tachyonpulse.db")
    sample_ms = int(os.environ.get("TACHYON_BENCH_SAMPLE_MS", "500"))
    settings = Settings(
        environment="production",
        log_level="WARNING",
        db_path=db_path,
        default_sample_interval_ms=sample_ms,
        watchdog_enabled=True,
    )
    app = create_app(settings)

    @app.get("/bench/work")
    async def tachyon_bench_work() -> dict[str, int]:
        await asyncio.sleep(0)
        return _bench_work_payload()

    return app


app = create_benchmark_app()
