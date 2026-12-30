"""FastAPI liveness and readiness probe routers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse

ReadinessCheck = Callable[[], Awaitable[bool]]


def create_health_router(checks: Mapping[str, ReadinessCheck] | None = None) -> APIRouter:
    """Create an APIRouter exposing GET /health/live and GET /health/ready."""
    router = APIRouter(tags=["health"])
    check_map = dict(checks) if checks else {}

    @router.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive"}

    @router.get("/health/ready")
    async def ready() -> JSONResponse:
        results: dict[str, str] = {}
        all_ok = True
        for name, check_fn in check_map.items():
            try:
                ok = await check_fn()
            except Exception:
                ok = False
            results[name] = "ok" if ok else "error"
            if not ok:
                all_ok = False

        body = {"status": "ready" if all_ok else "not_ready", **results}
        code = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=code, content=body)

    return router
