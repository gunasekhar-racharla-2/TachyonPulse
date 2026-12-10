"""Standalone controlled FastAPI application used as an external QA target."""

from __future__ import annotations

import argparse
import os
import threading
import time
from fastapi import FastAPI, Query, Response
from fastapi.responses import RedirectResponse
import uvicorn

app = FastAPI(title="TachyonPulse QA Controlled Target")

_CATALOG = [(f"item-{i:04d}", (i % 50) + 1.25) for i in range(500)]
_CATALOG_MAP = dict(_CATALOG)
_ORDERS = [f"item-{(i * 5) % 500:04d}" for i in range(200)]


@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "healthy", "pid": os.getpid()}


@app.get("/slow-health")
async def slow_health(delay_ms: int = Query(default=1200, ge=10, le=10000)) -> dict[str, object]:
    time.sleep(delay_ms / 1000.0)
    return {"status": "delayed", "delay_ms": delay_ms}


@app.get("/status/{code}")
async def custom_status(code: int) -> Response:
    return Response(content=f'{{"status_code": {code}}}', status_code=code, media_type="application/json")


@app.get("/redirect")
async def redirect_endpoint() -> RedirectResponse:
    return RedirectResponse(url="/health", status_code=302)


@app.get("/work/cpu")
async def work_cpu(iters: int = Query(default=40000, ge=1, le=2000000)) -> dict[str, int]:
    acc = 0
    for i in range(iters):
        acc += (i * 31) % 97
    return {"acc": acc}


@app.get("/work/memory")
async def work_memory(mb: int = Query(default=8, ge=1, le=128)) -> dict[str, int]:
    buf = bytearray(mb * 1024 * 1024)
    for i in range(0, len(buf), 4096):
        buf[i] = 1
    return {"allocated_bytes": len(buf)}


@app.get("/work/threads")
async def work_threads(
    count: int = Query(default=3, ge=1, le=20),
    hold_ms: int = Query(default=250, ge=10, le=3000),
) -> dict[str, int]:
    done_event = threading.Event()
    started: list[threading.Thread] = []

    def _worker() -> None:
        done_event.wait(hold_ms / 1000.0)

    for idx in range(count):
        t = threading.Thread(target=_worker, name=f"qa-target-worker-{idx}", daemon=True)
        t.start()
        started.append(t)

    time.sleep(0.05)
    active = sum(1 for t in started if t.is_alive())
    done_event.set()
    for t in started:
        t.join(timeout=2.0)
    return {"spawned": count, "active_observed": active}


@app.get("/demo/orders")
async def demo_orders(mode: str = Query(default="slow")) -> dict[str, object]:
    total = 0.0
    if mode == "slow":
        for _ in range(15):
            for sku in _ORDERS:
                for cat_sku, price in _CATALOG:
                    if cat_sku == sku:
                        total += price * 1.1
                        break
    else:
        for _ in range(15):
            for sku in _ORDERS:
                price = _CATALOG_MAP.get(sku)
                if price is not None:
                    total += price * 1.1
    return {"mode": mode, "total": round(total, 2), "pid": os.getpid()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18050)
    args = parser.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
