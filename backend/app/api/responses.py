"""Reusable HTTP response envelope and exception mapping helpers for Sprint 6 endpoints."""

import math
from datetime import datetime, timezone
from typing import Any, Dict, Optional, TypeVar

from fastapi import Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from app.core.exceptions import (
    AppException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.schemas.common import ApiEnvelope, ApiErrorDetail, PaginationMeta

T = TypeVar("T")


def get_request_id(request: Request) -> Optional[str]:
    """Extract the correlation Request-ID populated by RequestIDMiddleware."""
    return getattr(request.state, "request_id", None)


def build_pagination(total: int, page: int, page_size: int) -> PaginationMeta:
    """Compute pagination metadata safely."""
    total_pages = math.ceil(total / page_size) if page_size > 0 else 0
    return PaginationMeta(
        total=max(0, total),
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


def success_envelope(request: Request, data: T) -> ApiEnvelope[T]:
    """Wrap a typed payload in the standardized Sprint 6 success envelope."""
    return ApiEnvelope[T](
        success=True,
        data=data,
        error=None,
        request_id=get_request_id(request),
        timestamp=datetime.now(timezone.utc),
    )


def error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Optional[Any] = None,
) -> JSONResponse:
    """Return a JSONResponse formatted in the standardized Sprint 6 failure envelope."""
    payload = ApiEnvelope[Any](
        success=False,
        data=None,
        error=ApiErrorDetail(code=code, message=message, details=details),
        request_id=get_request_id(request),
        timestamp=datetime.now(timezone.utc),
    )
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))


def map_domain_exception(request: Request, exc: Exception) -> JSONResponse:
    """Map domain/service exceptions to appropriate HTTP status codes without leaking internals."""
    if isinstance(exc, AppException):
        return error_response(
            request=request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
        )

    if isinstance(exc, ValueError):
        msg = str(exc)
        lowered = msg.lower()
        if "not found" in lowered:
            return error_response(request, status.HTTP_404_NOT_FOUND, "NOT_FOUND", msg)
        if "permission" in lowered or "unauthorized" in lowered or "does not belong" in lowered or "access denied" in lowered:
            return error_response(request, status.HTTP_403_FORBIDDEN, "FORBIDDEN", msg)
        if "locked" in lowered or "already" in lowered or "full" in lowered or "conflict" in lowered:
            return error_response(request, status.HTTP_409_CONFLICT, "CONFLICT", msg)
        return error_response(request, status.HTTP_400_BAD_REQUEST, "INVALID_OPERATION", msg)

    return error_response(
        request=request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_ERROR",
        message="An unexpected error occurred.",
    )


def standard_error_responses() -> Dict[int | str, Dict[str, Any]]:
    """OpenAPI error response metadata shared across protected Sprint 6 routes."""
    return {
        400: {"model": ApiEnvelope[Any], "description": "Invalid operation or domain rule violation"},
        401: {"model": ApiEnvelope[Any], "description": "Authentication required"},
        403: {"model": ApiEnvelope[Any], "description": "Insufficient permissions or ownership mismatch"},
        404: {"model": ApiEnvelope[Any], "description": "Requested resource not found"},
        409: {"model": ApiEnvelope[Any], "description": "Resource state conflict"},
        422: {"model": ApiEnvelope[Any], "description": "Request validation error"},
    }


__all__ = [
    "AppException",
    "ConflictException",
    "ForbiddenException",
    "NotFoundException",
    "ValidationException",
    "build_pagination",
    "error_response",
    "get_request_id",
    "map_domain_exception",
    "standard_error_responses",
    "success_envelope",
]
