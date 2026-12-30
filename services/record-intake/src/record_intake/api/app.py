"""FastAPI application factory for Record Intake Service."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI
from platform_common.db.engine import (
    check_db_connection,
    create_async_engine_from_url,
    create_session_factory,
)
from platform_common.db.outbox import OutboxPublisher
from platform_common.kafka.consumer import KafkaConsumerRunner
from platform_common.kafka.producer import KafkaProducerWrapper
from platform_common.observability.health import create_health_router
from platform_common.observability.logging import configure_logging
from platform_common.observability.metrics import create_metrics_router

from record_intake.application.processor import RecordIntakeProcessor
from record_intake.config import IntakeSettings
from record_intake.infrastructure.tables import outbox_events

SOURCE_PAYMENT_RECORDS_TOPIC = "source-payment-records"


def create_app(settings: IntakeSettings | None = None) -> FastAPI:
    """Construct the Record Intake FastAPI application with background workers."""
    cfg = settings or IntakeSettings()
    configure_logging(cfg.service_name, cfg.log_level)

    engine = create_async_engine_from_url(cfg.intake_db_url)
    session_factory = create_session_factory(engine)
    producer = KafkaProducerWrapper(
        cfg.kafka_bootstrap_servers,
        client_id=cfg.service_name,
    )
    processor = RecordIntakeProcessor(
        session_factory,
        service_name=cfg.service_name,
    )
    outbox_publisher = OutboxPublisher(
        session_factory,
        producer,
        batch_size=cfg.outbox_batch_size,
        poll_interval_seconds=cfg.outbox_poll_interval_seconds,
        table=outbox_events,
    )
    consumer = KafkaConsumerRunner(
        topics=(SOURCE_PAYMENT_RECORDS_TOPIC,),
        bootstrap_servers=cfg.kafka_bootstrap_servers,
        group_id=cfg.consumer_group_id,
        handler=processor.process_message,
    )

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop_event = asyncio.Event()
        await producer.start()
        await consumer.start()
        outbox_task = asyncio.create_task(outbox_publisher.run(stop_event))
        consumer_task = asyncio.create_task(consumer.run(stop_event))
        try:
            yield
        finally:
            stop_event.set()
            for task in (consumer_task, outbox_task):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            await consumer.stop()
            await producer.stop()
            await engine.dispose()

    app = FastAPI(title="Record Intake Service", lifespan=lifespan)
    app.include_router(
        create_health_router(
            checks={
                "database": lambda: check_db_connection(engine),
                "kafka_producer": lambda: _is_true(producer.is_connected),
                "kafka_consumer": lambda: _is_true(consumer.is_connected),
            }
        )
    )
    app.include_router(create_metrics_router())
    return app


async def _is_true(value: bool) -> bool:
    return value
