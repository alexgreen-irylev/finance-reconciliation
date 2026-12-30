"""Entrypoint for the Reconciliation Service."""

from __future__ import annotations

import asyncio
import sys

import uvicorn
from platform_common.db.engine import create_async_engine_from_url, create_session_factory
from platform_common.db.outbox import OutboxPublisher
from platform_common.kafka.consumer import ConsumedMessage, KafkaConsumerRunner, RetryPolicy
from platform_common.kafka.dlt import DltPublisher
from platform_common.kafka.producer import KafkaProducerWrapper
from platform_common.observability.logging import configure_logging
from platform_common.observability.metrics import ServiceMetrics
from sqlalchemy import text

from reconciliation.api.app import create_app
from reconciliation.application.service import (
    ACCEPTED_SOURCE_RECORDS_TOPIC,
    DeadlineWorker,
    ReconciliationService,
)
from reconciliation.config import ReconciliationSettings
from reconciliation.infrastructure.tables import OUTBOX_EVENTS_TABLE


async def _run() -> None:
    settings = ReconciliationSettings()
    configure_logging(settings.service_name, settings.log_level)

    engine = create_async_engine_from_url(settings.reconciliation_db_url)
    session_factory = create_session_factory(engine)
    producer = KafkaProducerWrapper(settings.kafka_bootstrap_servers)
    dlt_publisher = DltPublisher(producer)
    ServiceMetrics(settings.service_name)

    service = ReconciliationService(
        session_factory,
        dlt_publisher=dlt_publisher,
        service_name=settings.service_name,
        rule_version=settings.rule_version,
    )
    deadline_worker = DeadlineWorker(
        service,
        poll_interval_seconds=settings.deadline_poll_interval_seconds,
        batch_size=settings.deadline_batch_size,
    )
    outbox_publisher = OutboxPublisher(
        session_factory,
        producer,
        batch_size=settings.outbox_batch_size,
        poll_interval_seconds=settings.outbox_poll_interval_seconds,
        table=OUTBOX_EVENTS_TABLE,
    )

    async def _on_exhausted(
        message: ConsumedMessage,
        exc: Exception,
        attempt_count: int,
    ) -> None:
        await service.handle_exhausted_message(message, exc, attempt_count)

    consumer = KafkaConsumerRunner(
        topics=(ACCEPTED_SOURCE_RECORDS_TOPIC,),
        bootstrap_servers=settings.kafka_bootstrap_servers,
        group_id=settings.consumer_group_id,
        handler=service.process_accepted_record_message,
        on_exhausted=_on_exhausted,
        retry_policy=RetryPolicy(
            max_attempts=settings.retry_max_attempts,
            initial_backoff_seconds=settings.retry_initial_backoff_seconds,
        ),
    )

    async def _db_ready() -> bool:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    async def _kafka_ready() -> bool:
        return consumer.is_connected

    app = create_app(
        service,
        jwt_secret=settings.jwt_secret,
        jwt_algorithm=settings.jwt_algorithm,
        readiness_checks={"db": _db_ready, "kafka": _kafka_ready},
    )

    stop_event = asyncio.Event()
    await producer.start()
    await consumer.start()
    consumer_task = asyncio.create_task(consumer.run(stop_event))
    deadline_task = asyncio.create_task(deadline_worker.run(stop_event))
    outbox_task = asyncio.create_task(outbox_publisher.run(stop_event))

    server = uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8002, log_level="info"))
    try:
        await server.serve()
    finally:
        stop_event.set()
        await asyncio.gather(consumer_task, deadline_task, outbox_task, return_exceptions=True)
        await consumer.stop()
        await producer.stop()
        await engine.dispose()


def main() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_run())


if __name__ == "__main__":
    main()
