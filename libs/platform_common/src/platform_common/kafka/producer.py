"""Async Kafka producer wrapper built on aiokafka."""

from __future__ import annotations

from typing import Protocol

from aiokafka import AIOKafkaProducer


class MessagePublisher(Protocol):
    """Abstract async publisher interface for testability and decoupling."""

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None: ...


class KafkaProducerWrapper:
    """Thin lifecycle and publish wrapper around AIOKafkaProducer."""

    def __init__(self, bootstrap_servers: str, *, client_id: str | None = None) -> None:
        self._bootstrap_servers = bootstrap_servers
        self._client_id = client_id
        self._producer: AIOKafkaProducer | None = None

    @property
    def is_connected(self) -> bool:
        """Return True when the underlying producer has been started."""
        return self._producer is not None

    async def start(self) -> None:
        """Initialize and start the Kafka producer."""
        if self._producer is not None:
            return
        producer = AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers,
            client_id=self._client_id,
            acks="all",
            enable_idempotence=True,
        )
        await producer.start()
        self._producer = producer

    async def stop(self) -> None:
        """Flush and close the Kafka producer."""
        if self._producer is None:
            return
        try:
            await self._producer.stop()
        finally:
            self._producer = None

    async def publish(
        self,
        *,
        topic: str,
        key: bytes | None,
        value: bytes,
        headers: list[tuple[str, bytes]] | None = None,
    ) -> None:
        """Publish a message and wait for broker acknowledgement."""
        if self._producer is None:
            raise RuntimeError("KafkaProducerWrapper must be started before publishing")
        await self._producer.send_and_wait(
            topic=topic,
            key=key,
            value=value,
            headers=headers,
        )
