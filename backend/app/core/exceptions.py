from typing import Any, Dict

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppException(Exception):
    """Base application exception."""

    def __init__(
        self,
        message: str,
        code: str = "INTERNAL_ERROR",
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        details: Any = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details


class ValidationException(AppException):
    """Raised when request input validation fails."""

    def __init__(self, message: str, code: str = "VALIDATION_FAILED", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            details=details,
        )


class AuthenticationException(AppException):
    """Raised on authentication failures."""

    def __init__(self, message: str, code: str = "AUTHENTICATION_FAILED", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_401_UNAUTHORIZED,
            details=details,
        )


class ForbiddenException(AppException):
    """Raised when access is forbidden (RBAC, disabled, lockout)."""

    def __init__(self, message: str, code: str = "FORBIDDEN", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_403_FORBIDDEN,
            details=details,
        )


class NotFoundException(AppException):
    """Raised when a requested resource is not found."""

    def __init__(self, message: str, code: str = "NOT_FOUND", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_404_NOT_FOUND,
            details=details,
        )


class ConflictException(AppException):
    """Raised when resource state conflicts with registration/creation (e.g. duplicate email)."""

    def __init__(self, message: str, code: str = "CONFLICT", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_409_CONFLICT,
            details=details,
        )


class DatabaseException(AppException):
    """Raised when query execution encounters database errors."""

    def __init__(self, message: str, code: str = "DATABASE_ERROR", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            details=details,
        )


class AccountLockedException(ForbiddenException):
    """Raised when account is locked out temporarily due to brute force protection."""

    def __init__(self, message: str, details: Any = None):
        super().__init__(
            message=message,
            code="ACCOUNT_LOCKED",
            details=details,
        )


class RateLimitException(AppException):
    """Raised when an IP rate limit is exceeded."""

    def __init__(self, message: str, code: str = "RATE_LIMIT_EXCEEDED", details: Any = None):
        super().__init__(
            message=message,
            code=code,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            details=details,
        )


async def app_exception_handler(request: Request, exc: AppException) -> JSONResponse:
    """Global handler for custom AppException."""
    request_id = getattr(request.state, "request_id", None)
    content: Dict[str, Any] = {
        "status": "error",
        "code": exc.code,
        "message": exc.message,
    }
    if exc.details is not None:
        content["details"] = exc.details
    if request_id:
        content["request_id"] = request_id

    headers = {}
    if exc.status_code == status.HTTP_401_UNAUTHORIZED:
        headers["WWW-Authenticate"] = "Bearer"
    elif exc.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
        if exc.details and "retry_after" in exc.details:
            headers["Retry-After"] = str(exc.details["retry_after"])

    return JSONResponse(
        status_code=exc.status_code,
        content=content,
        headers=headers,
    )


async def starlette_http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Formatter for standard FastAPI/Starlette HTTPExceptions."""
    request_id = getattr(request.state, "request_id", None)
    content = {
        "status": "error",
        "code": "HTTP_ERROR",
        "message": exc.detail,
    }
    if request_id:
        content["request_id"] = request_id
    
    headers = exc.headers or {}
    return JSONResponse(status_code=exc.status_code, content=content, headers=headers)


async def request_validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Formatter for default Pydantic request body validation errors."""
    request_id = getattr(request.state, "request_id", None)
    content = {
        "status": "error",
        "code": "VALIDATION_FAILED",
        "message": "Input validation failed.",
        "details": exc.errors(),
    }
    if request_id:
        content["request_id"] = request_id
    return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=content)


def register_exception_handlers(app: FastAPI) -> None:
    """Registers domain and default Starlette exception mapping handlers."""
    app.add_exception_handler(AppException, app_exception_handler)  # pyright: ignore[reportArgumentType]
    app.add_exception_handler(StarletteHTTPException, starlette_http_exception_handler)  # pyright: ignore[reportArgumentType]
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)  # pyright: ignore[reportArgumentType]
