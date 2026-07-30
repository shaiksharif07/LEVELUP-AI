"""Generic engine result container for business engines."""

from typing import Any, Generic, List, Optional, TypeVar

T = TypeVar("T")


class EngineResult(Generic[T]):
    """Standard generic execution result returned by domain engines."""

    def __init__(
        self,
        success: bool,
        data: Optional[T] = None,
        errors: Optional[List[str]] = None,
        error_code: Optional[str] = None,
        events: Optional[List[Any]] = None,
    ) -> None:
        self.success = success
        self.data = data
        self.errors = errors or []
        self.error_code = error_code
        self.events = events or []

    @classmethod
    def ok(cls, data: T, events: Optional[List[Any]] = None) -> "EngineResult[T]":
        """Create a successful engine result."""
        return cls(success=True, data=data, events=events)

    @classmethod
    def fail(
        cls,
        error: str,
        code: Optional[str] = None,
        errors: Optional[List[str]] = None,
    ) -> "EngineResult[T]":
        """Create a failed engine result."""
        all_errors = [error]
        if errors:
            all_errors.extend(errors)
        return cls(success=False, data=None, errors=all_errors, error_code=code)

    @property
    def primary_error(self) -> Optional[str]:
        """Return the primary error message if available."""
        return self.errors[0] if self.errors else None
