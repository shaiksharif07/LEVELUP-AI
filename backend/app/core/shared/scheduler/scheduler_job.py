"""Reusable Scheduler Framework defining JobContext, JobResult, and SchedulerJob."""

import logging
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


@dataclass
class JobContext:
    """Execution context provided to a scheduler job."""

    job_name: str
    job_id: uuid.UUID = field(default_factory=uuid.uuid4)
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    parameters: Dict[str, Any] = field(default_factory=dict)


@dataclass
class JobResult:
    """Execution result produced by a scheduler job."""

    job_name: str
    job_id: uuid.UUID
    success: bool
    processed_count: int = 0
    duration_ms: float = 0.0
    error_message: Optional[str] = None
    metrics: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def ok(
        cls,
        context: JobContext,
        processed_count: int,
        duration_ms: float,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> "JobResult":
        """Create a successful job result."""
        return cls(
            job_name=context.job_name,
            job_id=context.job_id,
            success=True,
            processed_count=processed_count,
            duration_ms=duration_ms,
            metrics=metrics or {},
        )

    @classmethod
    def fail(
        cls,
        context: JobContext,
        error_message: str,
        duration_ms: float,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> "JobResult":
        """Create a failed job result."""
        return cls(
            job_name=context.job_name,
            job_id=context.job_id,
            success=False,
            error_message=error_message,
            duration_ms=duration_ms,
            metrics=metrics or {},
        )


class SchedulerJob(ABC):
    """Abstract base class for all background scheduler jobs."""

    @property
    @abstractmethod
    def job_name(self) -> str:
        """Name of the background job."""
        pass

    @abstractmethod
    def _run_job(self, db: Session | AsyncSession, context: JobContext) -> JobResult:
        """Internal job execution logic implemented by subclasses."""
        pass

    def run(
        self,
        db: Session | AsyncSession,
        parameters: Optional[Dict[str, Any]] = None,
    ) -> JobResult:
        """Execute job with telemetry, logging, timing, and error handling."""
        context = JobContext(job_name=self.job_name, parameters=parameters or {})
        start_time = time.perf_counter()
        logger.info(f"Starting scheduler job '{self.job_name}' [ID: {context.job_id}].")

        try:
            result = self._run_job(db, context)
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            result.duration_ms = duration_ms
            logger.info(
                f"Scheduler job '{self.job_name}' completed successfully in {duration_ms:.2f}ms. "
                f"Processed: {result.processed_count}."
            )
            return result
        except Exception as e:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            error_msg = str(e)
            logger.error(
                f"Scheduler job '{self.job_name}' failed after {duration_ms:.2f}ms: {error_msg}",
                exc_info=True,
            )
            return JobResult.fail(context=context, error_message=error_msg, duration_ms=duration_ms)
