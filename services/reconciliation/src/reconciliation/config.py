"""Environment-driven settings for the Reconciliation Service."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class ReconciliationSettings(BaseSettings):
    """Configuration loaded from environment variables / `.env`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    reconciliation_db_url: str
    kafka_bootstrap_servers: str = "192.168.56.50:9092"
    jwt_secret: str = "dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    log_level: str = "INFO"
    service_name: str = "reconciliation-service"
    consumer_group_id: str = "reconciliation-group"
    rule_version: str = "mvp-v1"
    deadline_poll_interval_seconds: float = 5.0
    deadline_batch_size: int = 200
    outbox_poll_interval_seconds: float = 0.2
    outbox_batch_size: int = 100
    retry_max_attempts: int = 3
    retry_initial_backoff_seconds: float = 0.2
