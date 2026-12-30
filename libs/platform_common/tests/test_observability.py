"""Unit tests for structured logging, health probes, and Prometheus metrics."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from platform_common.observability.health import create_health_router
from platform_common.observability.logging import (
    REDACTED_VALUE,
    bind_correlation_id,
    clear_correlation_id,
    configure_logging,
    get_logger,
    redact_sensitive_fields,
)
from platform_common.observability.metrics import ServiceMetrics, create_metrics_router
from prometheus_client import CollectorRegistry


def test_redact_sensitive_fields_masks_nested_secrets() -> None:
    event = {
        "event": "request_received",
        "password": "super-secret-password",
        "jwt_secret": "signing-key",
        "headers": {"Authorization": "Bearer abc.def.ghi", "X-Correlation-ID": "cid-1"},
        "nested": [{"api_key": "k-123"}, {"safe": "value"}],
    }
    redacted = redact_sensitive_fields(None, "info", dict(event))
    assert redacted["password"] == REDACTED_VALUE
    assert redacted["jwt_secret"] == REDACTED_VALUE
    assert redacted["headers"]["Authorization"] == REDACTED_VALUE
    assert redacted["headers"]["X-Correlation-ID"] == "cid-1"
    assert redacted["nested"][0]["api_key"] == REDACTED_VALUE
    assert redacted["nested"][1]["safe"] == "value"


def test_configure_logging_emits_json_with_correlation_id(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("test-service", "INFO")
    bind_correlation_id("01940b2a-6001-7000-8000-111122223333")
    try:
        logger = get_logger("test")
        logger.info("hello_world", password="do-not-log-this")
    finally:
        clear_correlation_id()

    out = capsys.readouterr().out.strip()
    payload = json.loads(out)
    assert payload["event"] == "hello_world"
    assert payload["service"] == "test-service"
    assert payload["correlation_id"] == "01940b2a-6001-7000-8000-111122223333"
    assert payload["password"] == REDACTED_VALUE


async def test_health_endpoints_live_and_ready() -> None:
    async def ok_check() -> bool:
        return True

    app_ok = FastAPI()
    app_ok.include_router(create_health_router({"db": ok_check, "kafka": ok_check}))
    async with AsyncClient(transport=ASGITransport(app=app_ok), base_url="http://test") as client:
        live_resp = await client.get("/health/live")
        assert live_resp.status_code == 200
        assert live_resp.json() == {"status": "alive"}

        ready_resp = await client.get("/health/ready")
        assert ready_resp.status_code == 200
        assert ready_resp.json() == {"status": "ready", "db": "ok", "kafka": "ok"}

    async def failing_check() -> bool:
        raise ConnectionError("down")

    app_fail = FastAPI()
    app_fail.include_router(create_health_router({"db": ok_check, "kafka": failing_check}))
    async with AsyncClient(transport=ASGITransport(app=app_fail), base_url="http://test") as client:
        resp = await client.get("/health/ready")
        assert resp.status_code == 503
        assert resp.json() == {"status": "not_ready", "db": "ok", "kafka": "error"}


async def test_metrics_endpoint_exposes_prometheus_text() -> None:
    registry = CollectorRegistry()
    metrics = ServiceMetrics("test-service", registry=registry)
    metrics.messages_processed_total.labels(
        service="test-service",
        topic="sample-topic",
        status="ok",
    ).inc()

    app = FastAPI()
    app.include_router(create_metrics_router(registry))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/metrics")
        assert resp.status_code == 200
        assert "text/plain" in resp.headers["content-type"]
        assert "frp_messages_processed_total" in resp.text
