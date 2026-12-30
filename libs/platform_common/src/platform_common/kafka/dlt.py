"""Dead-letter topic naming, headers, and publishing helpers.

Matches docs/04-schemas/kafka-events.md Section 5.7.
"""

from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from platform_common.kafka.producer import MessagePublisher
from platform_common.types import AwareDatetime


class DltMetadata(BaseModel):
    """Metadata attached as `x-dlt-*` Kafka headers on dead-lettered messages."""

    model_config = ConfigDict(frozen=True)

    failed_work_id: UUID
    service: str
    original_topic: str
    original_partition: int = Field(ge=0)
    original_offset: int = Field(ge=0)
    reason: str
    attempt_count: int = Field(ge=1)
    failed_at: AwareDatetime


def build_dlt_topic_name(source_topic: str) -> str:
    """Return the conventional dead-letter topic name `<source-topic>.dlt`."""
    return f"{source_topic}.dlt"


def build_dlt_headers(metadata: DltMetadata) -> list[tuple[str, bytes]]:
    """Build the standard `x-dlt-*` Kafka header list matching kafka-events.md."""
    return [
        ("x-dlt-failed-work-id", str(metadata.failed_work_id).encode("utf-8")),
        ("x-dlt-service", metadata.service.encode("utf-8")),
        ("x-dlt-original-topic", metadata.original_topic.encode("utf-8")),
        ("x-dlt-original-partition", str(metadata.original_partition).encode("utf-8")),
        ("x-dlt-original-offset", str(metadata.original_offset).encode("utf-8")),
        ("x-dlt-reason", metadata.reason.encode("utf-8")),
        ("x-dlt-attempt-count", str(metadata.attempt_count).encode("utf-8")),
        ("x-dlt-failed-at", metadata.failed_at.isoformat().encode("utf-8")),
    ]


class DltPublisher:
    """Publishes failed raw message bytes to `<source-topic>.dlt` with standard headers."""

    def __init__(self, publisher: MessagePublisher) -> None:
        self._publisher = publisher

    async def publish_to_dlt(
        self,
        *,
        raw_value: bytes,
        key: bytes | None,
        metadata: DltMetadata,
        dlt_topic: str | None = None,
    ) -> str:
        """Publish raw bytes and original key to the DLT and return the target topic."""
        target_topic = dlt_topic or build_dlt_topic_name(metadata.original_topic)
        await self._publisher.publish(
            topic=target_topic,
            key=key,
            value=raw_value,
            headers=build_dlt_headers(metadata),
        )
        return target_topic
