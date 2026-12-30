"""Prometheus metrics registry and FastAPI /metrics router."""

from __future__ import annotations

from fastapi import APIRouter, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Counter,
    generate_latest,
)


class ServiceMetrics:
    """Base technical metrics shared by services, scoped to a CollectorRegistry."""

    def __init__(
        self,
        service_name: str,
        *,
        registry: CollectorRegistry = REGISTRY,
    ) -> None:
        self.service_name = service_name
        self.registry = registry
        self.messages_processed_total = Counter(
            "frp_messages_processed_total",
            "Total Kafka messages processed by service and status",
            labelnames=("service", "topic", "status"),
            registry=registry,
        )
        self.dlt_published_total = Counter(
            "frp_dlt_published_total",
            "Total messages published to a dead-letter topic",
            labelnames=("service", "original_topic"),
            registry=registry,
        )


def create_metrics_router(registry: CollectorRegistry | None = None) -> APIRouter:
    """Create an APIRouter exposing GET /metrics in Prometheus text format."""
    target_registry = registry if registry is not None else REGISTRY
    router = APIRouter(tags=["observability"])

    @router.get("/metrics")
    async def metrics() -> Response:
        return Response(
            content=generate_latest(target_registry),
            media_type=CONTENT_TYPE_LATEST,
        )

    return router
