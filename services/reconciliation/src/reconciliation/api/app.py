"""FastAPI application factory for the Reconciliation Service."""

from __future__ import annotations

from collections.abc import Mapping

from fastapi import FastAPI
from platform_common.observability.health import ReadinessCheck, create_health_router
from platform_common.observability.metrics import create_metrics_router
from prometheus_client import REGISTRY, CollectorRegistry

from reconciliation.api.routes import create_reconciliation_router
from reconciliation.application.service import ReconciliationService


def create_app(
    service: ReconciliationService,
    *,
    jwt_secret: str,
    jwt_algorithm: str = "HS256",
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
    metrics_registry: CollectorRegistry | None = None,
) -> FastAPI:
    """Build the FastAPI application with retry, health, and metrics endpoints."""
    app = FastAPI(title="Reconciliation Service", version="0.1.0")
    app.include_router(
        create_reconciliation_router(
            service,
            jwt_secret=jwt_secret,
            jwt_algorithm=jwt_algorithm,
        )
    )
    app.include_router(create_health_router(readiness_checks))
    app.include_router(create_metrics_router(metrics_registry or REGISTRY))
    return app
