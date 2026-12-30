"""Unit tests for EventEnvelope validation and serialization."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from platform_common.envelope import EventEnvelope
from pydantic import BaseModel, ValidationError


class _SamplePayload(BaseModel):
    code: str
    count: int


def _valid_envelope_dict(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "event_id": str(uuid4()),
        "event_type": "SAMPLE_EVENT_RECORDED",
        "schema_version": 1,
        "event_time": datetime(2026, 12, 27, 12, 0, tzinfo=UTC).isoformat(),
        "correlation_id": str(uuid4()),
        "producer": "sample-service",
        "business_key": "KEY-001|2026-12-27",
        "payload": {"code": "OK", "count": 2},
    }
    data.update(overrides)
    return data


def test_envelope_round_trip_with_typed_payload() -> None:
    raw = json.dumps(_valid_envelope_dict()).encode("utf-8")
    parsed = EventEnvelope[_SamplePayload].from_kafka_bytes(raw)
    assert parsed.payload == _SamplePayload(code="OK", count=2)

    serialized = parsed.to_kafka_bytes()
    reparsed = EventEnvelope[_SamplePayload].from_kafka_bytes(serialized)
    assert reparsed == parsed


def test_envelope_ignores_unknown_fields() -> None:
    data = _valid_envelope_dict(future_optional_field="keep-compatible")
    parsed = EventEnvelope[dict[str, Any]].model_validate(data)
    assert parsed.schema_version == 1
    assert not hasattr(parsed, "future_optional_field")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event_type", "lowercase_event"),
        ("event_type", "BAD-EVENT"),
        ("event_type", ""),
        ("schema_version", 0),
        ("schema_version", -1),
        ("event_time", "2026-12-27T12:00:00"),
        ("event_id", "not-a-uuid"),
        ("correlation_id", "not-a-uuid"),
        ("producer", "   "),
        ("business_key", ""),
    ],
)
def test_envelope_rejects_invalid_fields(field: str, value: Any) -> None:
    data = _valid_envelope_dict(**{field: value})
    with pytest.raises(ValidationError):
        EventEnvelope[dict[str, Any]].model_validate(data)
