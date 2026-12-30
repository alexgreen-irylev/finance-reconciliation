"""Runtime configuration for Record Intake Service."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class IntakeSettings(BaseSettings):
    """Settings loaded from environment variables / `.env`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    intake_db_url: str
    kafka_bootstrap_servers: str = "192.168.56.50:9092"
    log_level: str = "INFO"
    service_name: str = "record-intake-service"
    consumer_group_id: str = "record-intake-group"
    outbox_poll_interval_seconds: float = 0.2
    outbox_batch_size: int = 100
