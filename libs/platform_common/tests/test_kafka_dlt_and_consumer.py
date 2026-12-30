"""Unit tests for Kafka DLT publishing and consumer retry/commit semantics."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from aiokafka import TopicPartition
from platform_common.kafka.consumer import (
    ConsumedMessage,
    KafkaConsumerRunner,
    NonRetryableError,
    RetryPolicy,
)
from platform_common.kafka.dlt import (
    DltMetadata,
    DltPublisher,
    build_dlt_headers,
    build_dlt_topic_name,
)


class _RecordingPublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bytes | None, bytes, list[tuple[str, bytes]]]] = []

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None:
        self.calls.append((topic, key, value, headers or []))


def _sample_message() -> ConsumedMessage:
    return ConsumedMessage(
        topic="sample-topic",
        partition=1,
        offset=4821,
        key=b"BK-1|2026-12-27",
        value=b'{"raw":"bytes"}',
    )


async def test_dlt_publisher_sends_raw_bytes_and_all_standard_headers() -> None:
    failed_work_id = uuid4()
    failed_at = datetime(2026, 12, 27, 14, 35, tzinfo=UTC)
    metadata = DltMetadata(
        failed_work_id=failed_work_id,
        service="sample-service",
        original_topic="sample-topic",
        original_partition=1,
        original_offset=4821,
        reason="DB_TRANSIENT_TIMEOUT",
        attempt_count=3,
        failed_at=failed_at,
    )

    assert build_dlt_topic_name("sample-topic") == "sample-topic.dlt"
    assert len(build_dlt_headers(metadata)) == 8

    recorder = _RecordingPublisher()
    dlt = DltPublisher(recorder)
    target = await dlt.publish_to_dlt(
        raw_value=b'{"raw":"bytes"}',
        key=b"BK-1|2026-12-27",
        metadata=metadata,
    )

    assert target == "sample-topic.dlt"
    assert len(recorder.calls) == 1
    topic, key, value, headers = recorder.calls[0]
    assert topic == "sample-topic.dlt"
    assert key == b"BK-1|2026-12-27"
    assert value == b'{"raw":"bytes"}'
    assert dict(headers) == {
        "x-dlt-failed-work-id": str(failed_work_id).encode("utf-8"),
        "x-dlt-service": b"sample-service",
        "x-dlt-original-topic": b"sample-topic",
        "x-dlt-original-partition": b"1",
        "x-dlt-original-offset": b"4821",
        "x-dlt-reason": b"DB_TRANSIENT_TIMEOUT",
        "x-dlt-attempt-count": b"3",
        "x-dlt-failed-at": failed_at.isoformat().encode("utf-8"),
    }


async def test_consumer_retries_transient_error_with_backoff_then_succeeds() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def handler(_msg: ConsumedMessage) -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TimeoutError("temporary failure")

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    runner = KafkaConsumerRunner(
        topics=["sample-topic"],
        bootstrap_servers="localhost:9092",
        group_id="test-group",
        handler=handler,
        retry_policy=RetryPolicy(
            max_attempts=3,
            initial_backoff_seconds=0.1,
            backoff_multiplier=2.0,
            max_backoff_seconds=1.0,
        ),
        sleep_fn=fake_sleep,
    )

    assert await runner.process_message(_sample_message()) is True
    assert attempts == 3
    assert sleeps == [0.1, 0.2]


async def test_consumer_invokes_on_exhausted_after_max_attempts() -> None:
    exhausted_calls: list[tuple[str, int]] = []
    sleeps: list[float] = []

    async def handler(_msg: ConsumedMessage) -> None:
        raise RuntimeError("still failing")

    async def on_exhausted(_msg: ConsumedMessage, exc: Exception, count: int) -> None:
        exhausted_calls.append((str(exc), count))

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    runner = KafkaConsumerRunner(
        topics=["sample-topic"],
        bootstrap_servers="localhost:9092",
        group_id="test-group",
        handler=handler,
        on_exhausted=on_exhausted,
        retry_policy=RetryPolicy(max_attempts=3, initial_backoff_seconds=0.1),
        sleep_fn=fake_sleep,
    )

    assert await runner.process_message(_sample_message()) is True
    assert exhausted_calls == [("still failing", 3)]
    assert sleeps == [0.1, 0.2]


async def test_consumer_skips_retries_on_non_retryable_error() -> None:
    exhausted_calls: list[int] = []
    sleeps: list[float] = []

    async def handler(_msg: ConsumedMessage) -> None:
        raise NonRetryableError("invalid schema")

    async def on_exhausted(_msg: ConsumedMessage, _exc: Exception, count: int) -> None:
        exhausted_calls.append(count)

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    runner = KafkaConsumerRunner(
        topics=["sample-topic"],
        bootstrap_servers="localhost:9092",
        group_id="test-group",
        handler=handler,
        on_exhausted=on_exhausted,
        sleep_fn=fake_sleep,
    )

    assert await runner.process_message(_sample_message()) is True
    assert exhausted_calls == [1]
    assert sleeps == []


async def test_consumer_returns_false_without_on_exhausted_handler() -> None:
    async def handler(_msg: ConsumedMessage) -> None:
        raise RuntimeError("boom")

    async def fake_sleep(_delay: float) -> None:
        return None

    runner = KafkaConsumerRunner(
        topics=["sample-topic"],
        bootstrap_servers="localhost:9092",
        group_id="test-group",
        handler=handler,
        on_exhausted=None,
        retry_policy=RetryPolicy(max_attempts=2),
        sleep_fn=fake_sleep,
    )

    assert await runner.process_message(_sample_message()) is False


async def test_consumer_enforces_manual_offset_commit() -> None:
    fake_consumer = AsyncMock()
    with patch(
        "platform_common.kafka.consumer.AIOKafkaConsumer",
        return_value=fake_consumer,
    ) as mock_cls:

        async def handler(_msg: ConsumedMessage) -> None:
            return None

        runner = KafkaConsumerRunner(
            topics=["sample-topic"],
            bootstrap_servers="localhost:9092",
            group_id="test-group",
            handler=handler,
        )
        await runner.start()
        assert mock_cls.call_args.kwargs["enable_auto_commit"] is False

        await runner.commit_message(_sample_message())
        fake_consumer.commit.assert_awaited_once_with({TopicPartition("sample-topic", 1): 4822})
        await runner.stop()
