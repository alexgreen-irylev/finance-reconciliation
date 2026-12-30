"""FastAPI routes for the Reconciliation Service (`docs/04-schemas/rest-api.md` Section 8)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from platform_common.observability.logging import bind_correlation_id, clear_correlation_id

from reconciliation.api.auth import (
    AuthError,
    authenticate_request,
    require_role,
    resolve_correlation_id,
)
from reconciliation.application.service import ReconciliationService
from reconciliation.domain.models import (
    FailedWorkNotFoundError,
    RetryExecutionFailedError,
    RetryInProgressError,
    WorkAlreadyCompletedError,
    WorkNotRetryableError,
)


def _error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    correlation_id: UUID,
    details: dict[str, Any] | None = None,
) -> JSONResponse:
    body = {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "correlation_id": str(correlation_id),
        }
    }
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers={"X-Correlation-ID": str(correlation_id)},
    )


def create_reconciliation_router(
    service: ReconciliationService,
    *,
    jwt_secret: str,
    jwt_algorithm: str = "HS256",
) -> APIRouter:
    """Create the APIRouter for operator manual retry endpoints."""
    router = APIRouter(prefix="/api/v1/reconciliation", tags=["reconciliation"])

    @router.post("/retries/{failed_work_id}")
    async def retry_failed_work(failed_work_id: UUID, request: Request) -> JSONResponse:
        correlation_id = resolve_correlation_id(request)
        bind_correlation_id(str(correlation_id))
        try:
            try:
                user = authenticate_request(
                    request,
                    jwt_secret=jwt_secret,
                    jwt_algorithm=jwt_algorithm,
                )
                require_role(user, "OPERATOR")
            except AuthError as exc:
                return _error_response(
                    status_code=exc.status_code,
                    code=exc.code,
                    message=exc.message,
                    correlation_id=correlation_id,
                )

            try:
                result = await service.execute_manual_retry(
                    failed_work_id,
                    actor=user.username,
                    correlation_id=correlation_id,
                )
            except FailedWorkNotFoundError:
                return _error_response(
                    status_code=status.HTTP_404_NOT_FOUND,
                    code="NOT_FOUND",
                    message=f"Failed work item {failed_work_id} was not found.",
                    correlation_id=correlation_id,
                )
            except WorkAlreadyCompletedError as exc:
                return _error_response(
                    status_code=status.HTTP_409_CONFLICT,
                    code="WORK_ALREADY_COMPLETED",
                    message="Work item has already been completed.",
                    correlation_id=correlation_id,
                    details={"current_result": exc.current_result},
                )
            except WorkNotRetryableError as exc:
                return _error_response(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    code="WORK_NOT_RETRYABLE",
                    message=f"Work item is not retryable: {exc.reason}",
                    correlation_id=correlation_id,
                )
            except RetryInProgressError:
                return _error_response(
                    status_code=status.HTTP_409_CONFLICT,
                    code="RETRY_IN_PROGRESS",
                    message="Another retry is already in progress for this work item.",
                    correlation_id=correlation_id,
                )
            except RetryExecutionFailedError as exc:
                return _error_response(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    code="RETRY_FAILED",
                    message=f"Manual retry failed: {exc.reason}",
                    correlation_id=correlation_id,
                )

            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=result,
                headers={"X-Correlation-ID": str(correlation_id)},
            )
        finally:
            clear_correlation_id()

    return router
