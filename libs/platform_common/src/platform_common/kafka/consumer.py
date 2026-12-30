"""Async Kafka consumer loop with manual offset commit, retry backoff, and DLT hook."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from aiokafka import AIOKafkaConsumer, TopicPartition


class NonRetryableError(Exception):
    """Raised when a message failure is permanent and should skip transient retries."""


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Exponential backoff retry policy for transient consumer failures."""

    max_attempts: int = 3
    initial_backoff_seconds: float = 0.2
    backoff_multiplier: float = 2.0
    max_backoff_seconds: float = 5.0

    def delay_for_attempt(self, attempt: int) -> float:
        """Return backoff delay in seconds after the given 1-based failed attempt."""
        exponent = max(attempt - 1, 0)
        delay = self.initial_backoff_seconds * (self.backoff_multiplier**exponent)
        return min(delay, self.max_backoff_seconds)


@dataclass(frozen=True, slots=True)
class ConsumedMessage:
    """Immutable wrapper over a Kafka record passed to consumer handlers."""

    topic: str
    partition: int
    offset: int
    key: bytes | None
    value: bytes
    headers: tuple[tuple[str, bytes], ...] = ()
    timestamp_ms: int | None = None


MessageHandler = Callable[[ConsumedMessage], Awaitable[None]]
ExhaustedHandler = Callable[[ConsumedMessage, Exception, int], Awaitable[None]]
SleepFn = Callable[[float], Awaitable[None]]


class KafkaConsumerRunner:
    """Runs an aiokafka consumer with `enable_auto_commit=False` and post-DB commits."""

    def __init__(
        self,
        *,
        topics: Sequence[str],
        bootstrap_servers: str,
        group_id: str,
        handler: MessageHandler,
        on_exhausted: ExhaustedHandler | None = None,
        retry_policy: RetryPolicy | None = None,
        sleep_fn: SleepFn = asyncio.sleep,
        auto_offset_reset: str = "earliest",
    ) -> None:
        self._topics = tuple(topics)
        self._bootstrap_servers = bootstrap_servers
        self._group_id = group_id
        self._handler = handler
        self._on_exhausted = on_exhausted
        self._retry_policy = retry_policy or RetryPolicy()
        self._sleep_fn = sleep_fn
        self._auto_offset_reset = auto_offset_reset
        self._consumer: AIOKafkaConsumer | None = None

    @property
    def is_connected(self) -> bool:
        """Return True when the underlying consumer has been started."""
        return self._consumer is not None

    async def start(self) -> None:
        """Start the Kafka consumer with manual offset commits enforced."""
        if self._consumer is not None:
            return
        consumer = AIOKafkaConsumer(
            *self._topics,
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._group_id,
            enable_auto_commit=False,
            auto_offset_reset=self._auto_offset_reset,
        )
        await consumer.start()
        self._consumer = consumer

    async def stop(self) -> None:
        """Stop and close the Kafka consumer."""
        if self._consumer is None:
            return
        try:
            await self._consumer.stop()
        finally:
            self._consumer = None

    async def process_message(self, message: ConsumedMessage) -> bool:
        """Process one message with retry/backoff.

        Returns True when the message was handled successfully or safely handed off to
        `on_exhausted` (meaning the offset is safe to commit). Returns False when
        processing failed and no `on_exhausted` handler is configured.
        """
        last_error: Exception | None = None
        attempts = 0
        for attempt in range(1, self._retry_policy.max_attempts + 1):
            attempts = attempt
            try:
                await self._handler(message)
                return True
            except NonRetryableError as exc:
                last_error = exc
                break
            except Exception as exc:
                last_error = exc
                if attempt < self._retry_policy.max_attempts:
                    await self._sleep_fn(self._retry_policy.delay_for_attempt(attempt))

        if last_error is not None and self._on_exhausted is not None:
            await self._on_exhausted(message, last_error, attempts)
            return True

        return False

    async def commit_message(self, message: ConsumedMessage) -> None:
        """Commit the next offset (`offset + 1`) for the processed message's partition."""
        if self._consumer is None:
            raise RuntimeError("KafkaConsumerRunner must be started before committing offsets")
        tp = TopicPartition(message.topic, message.partition)
        await self._consumer.commit({tp: message.offset + 1})

    async def run(self, stop_event: asyncio.Event) -> None:
        """Consume messages until `stop_event` is set, committing only after success."""
        if self._consumer is None:
            raise RuntimeError("KafkaConsumerRunner must be started before running")
        while not stop_event.is_set():
            records = await self._consumer.getmany(timeout_ms=500, max_records=50)
            for tp, batch in records.items():
                for raw in batch:
                    if stop_event.is_set():
                        return
                    message = ConsumedMessage(
                        topic=tp.topic,
                        partition=tp.partition,
                        offset=raw.offset,
                        key=raw.key,
                        value=raw.value if raw.value is not None else b"",
                        headers=tuple(raw.headers) if raw.headers else (),
                        timestamp_ms=raw.timestamp,
                    )
                    should_commit = await self.process_message(message)
                    if should_commit:
                        await self.commit_message(message)
