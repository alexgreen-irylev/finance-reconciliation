"""Pure domain models, enums, and exceptions for the Reconciliation Service."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any
from uuid import UUID


class SourceSystem(StrEnum):
    """Supported upstream payment source systems."""

    PPS = "PPS"
    OMS = "OMS"


class ResultType(StrEnum):
    """Reconciliation classification results."""

    WAITING = "WAITING"
    MATCHED = "MATCHED"
    MISSING = "MISSING"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"
    DUPLICATE = "DUPLICATE"


class TriggerReason(StrEnum):
    """Reason that triggered a reconciliation evaluation."""

    RECORD_ACCEPTED = "RECORD_ACCEPTED"
    DEADLINE_EXPIRED = "DEADLINE_EXPIRED"
    MANUAL_RETRY = "MANUAL_RETRY"


class FailedWorkStatus(StrEnum):
    """Lifecycle status of a dead-lettered / failed work item."""

    FAILED_ELIGIBLE = "FAILED_ELIGIBLE"
    FAILED_NON_RETRYABLE = "FAILED_NON_RETRYABLE"
    RETRY_IN_PROGRESS = "RETRY_IN_PROGRESS"
    COMPLETED = "COMPLETED"


@dataclass(frozen=True, slots=True)
class GroupSourceRecord:
    """Accepted source record belonging to a payment group."""

    accepted_record_id: UUID
    source_system: SourceSystem
    source_record_id: str
    amount: Decimal
    currency: str
    occurrence_time: datetime
    source_produced_time: datetime
    receipt_time: datetime


@dataclass(frozen=True, slots=True)
class AmountComparison:
    """Exact monetary comparison between the single PPS and single OMS record."""

    pps_amount: Decimal
    oms_amount: Decimal
    amount_difference: Decimal
    currency: str = "RUB"


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    """Deterministic output of evaluating a payment group's source records."""

    result_type: ResultType
    rule_version: str
    deadline_at: datetime
    evaluated_at: datetime
    explanation: str
    present_sources: tuple[SourceSystem, ...]
    missing_sources: tuple[SourceSystem, ...]
    duplicated_sources: tuple[SourceSystem, ...]
    comparison: AmountComparison | None


class ReconciliationDomainError(Exception):
    """Base exception for reconciliation domain errors."""


class FailedWorkNotFoundError(ReconciliationDomainError):
    """Raised when the requested failed_work_id does not exist."""


class WorkAlreadyCompletedError(ReconciliationDomainError):
    """Raised when attempting to retry a failed_work item that is already completed."""

    def __init__(self, current_result: dict[str, Any]) -> None:
        super().__init__("Work item has already been completed.")
        self.current_result = current_result


class WorkNotRetryableError(ReconciliationDomainError):
    """Raised when attempting to retry a FAILED_NON_RETRYABLE work item."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class RetryInProgressError(ReconciliationDomainError):
    """Raised when another retry attempt is already running for the same work item."""


class RetryExecutionFailedError(ReconciliationDomainError):
    """Raised when a manual retry attempt fails during re-execution."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason
