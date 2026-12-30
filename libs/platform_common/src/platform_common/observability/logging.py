"""Structured JSON logging with correlation_id propagation and secret redaction."""

from __future__ import annotations

import logging
from collections.abc import Mapping, MutableMapping
from contextvars import ContextVar
from typing import Any

import structlog

correlation_id_ctx: ContextVar[str | None] = ContextVar("correlation_id", default=None)

_SENSITIVE_KEY_PARTS = (
    "password",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "jwt",
    "dsn",
    "credential",
)
REDACTED_VALUE = "[REDACTED]"


def bind_correlation_id(correlation_id: str) -> None:
    """Bind a correlation_id to the current async context."""
    correlation_id_ctx.set(correlation_id)


def get_correlation_id() -> str | None:
    """Return the currently bound correlation_id, if any."""
    return correlation_id_ctx.get()


def clear_correlation_id() -> None:
    """Clear the correlation_id from the current async context."""
    correlation_id_ctx.set(None)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _redact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            k: REDACTED_VALUE if isinstance(k, str) and _is_sensitive_key(k) else _redact_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(item) for item in value]
    return value


def redact_sensitive_fields(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    """structlog processor that masks secret-bearing keys recursively."""
    for key in list(event_dict.keys()):
        if _is_sensitive_key(key):
            event_dict[key] = REDACTED_VALUE
        else:
            event_dict[key] = _redact_value(event_dict[key])
    return event_dict


def _inject_correlation_id(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    cid = correlation_id_ctx.get()
    if cid is not None and "correlation_id" not in event_dict:
        event_dict["correlation_id"] = cid
    return event_dict


def configure_logging(service_name: str, log_level: str = "INFO") -> None:
    """Configure structlog to emit JSON logs with correlation_id and redaction."""
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(format="%(message)s", level=level)

    def _inject_service(
        _logger: Any,
        _method_name: str,
        event_dict: MutableMapping[str, Any],
    ) -> MutableMapping[str, Any]:
        event_dict.setdefault("service", service_name)
        return event_dict

    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _inject_service,
            _inject_correlation_id,
            redact_sensitive_fields,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )


def get_logger(name: str | None = None) -> structlog.typing.FilteringBoundLogger:
    """Return a configured structlog bound logger."""
    logger: structlog.typing.FilteringBoundLogger = structlog.get_logger(name)
    return logger
