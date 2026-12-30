"""Standard Kafka event envelope matching docs/04-schemas/kafka-events.md."""

from __future__ import annotations

import re
from typing import Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from platform_common.types import AwareDatetime

_UPPER_SNAKE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class EventEnvelope[PayloadT = dict[str, Any]](BaseModel):
    """Generic event metadata wrapper shared across platform Kafka topics."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    event_id: UUID
    event_type: str
    schema_version: int = Field(default=1, ge=1)
    event_time: AwareDatetime
    correlation_id: UUID
    producer: str
    business_key: str
    payload: PayloadT

    @field_validator("event_type")
    @classmethod
    def _validate_event_type(cls, value: str) -> str:
        stripped = value.strip()
        if not _UPPER_SNAKE_RE.match(stripped):
            raise ValueError("event_type must be non-empty UPPER_SNAKE_CASE")
        return stripped

    @field_validator("producer", "business_key")
    @classmethod
    def _validate_non_empty(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("field must be a non-empty string")
        return stripped

    def to_kafka_bytes(self) -> bytes:
        """Serialize the envelope to UTF-8 JSON bytes."""
        return self.model_dump_json().encode("utf-8")

    @classmethod
    def from_kafka_bytes(cls, raw: bytes) -> Self:
        """Parse and validate a UTF-8 JSON envelope from Kafka bytes."""
        return cls.model_validate_json(raw.decode("utf-8"))
