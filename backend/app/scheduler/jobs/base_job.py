import logging
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from app.scheduler.config import SchedulerSettings
    from app.scheduler.interfaces import AbstractScheduler


class JobPriority(StrEnum):
    LOW = "LOW"
    NORMAL = "NORMAL"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


@dataclass
class JobContext:
    scheduler: "AbstractScheduler"
    settings: "SchedulerSettings"
    logger: logging.Logger
    correlation_id: uuid.UUID
    started_at: datetime
    execution_id: uuid.UUID = field(default_factory=uuid.uuid4)


class AbstractJob(ABC):
    id: str
    name: str
    description: str
    enabled: bool = True
    max_retries: int = 3
    retry_delay_seconds: int = 60
    version: str = "1.0"
    priority: JobPriority = JobPriority.NORMAL
    tags: List[str] = field(default_factory=list)

    # Status tracking (in-memory)
    last_run: Optional[datetime] = None
    last_success: Optional[datetime] = None
    last_failure: Optional[datetime] = None

    @abstractmethod
    def get_trigger(self, settings: "SchedulerSettings") -> Dict[str, Any]:
        """Returns trigger configuration dictionary (e.g. {'trigger': 'crontab', 'expr': '...'})"""
        pass

    @abstractmethod
    def validate(self, ctx: JobContext) -> bool:
        pass

    @abstractmethod
    def execute(self, ctx: JobContext) -> None:
        pass

    @abstractmethod
    def publish_events(self, ctx: JobContext) -> None:
        pass

    def before_run(self, ctx: JobContext) -> None:
        self.last_run = ctx.started_at
        ctx.logger.info(
            f"Job '{self.id}' starting.",
            extra={
                "component": "scheduler",
                "job_id": self.id,
                "correlation_id": str(ctx.correlation_id),
                "execution_id": str(ctx.execution_id),
                "version": self.version,
                "priority": self.priority.value,
            },
        )

    def after_run(self, ctx: JobContext) -> None:
        self.last_success = datetime.now()
        ctx.logger.info(
            f"Job '{self.id}' completed successfully.",
            extra={
                "component": "scheduler",
                "job_id": self.id,
                "correlation_id": str(ctx.correlation_id),
                "execution_id": str(ctx.execution_id),
            },
        )

    def handle_failure(self, error: Exception, ctx: JobContext) -> None:
        self.last_failure = datetime.now()
        ctx.logger.error(
            f"Job '{self.id}' failed: {str(error)}",
            exc_info=error,
            extra={
                "component": "scheduler",
                "job_id": self.id,
                "correlation_id": str(ctx.correlation_id),
                "execution_id": str(ctx.execution_id),
            },
        )

    def run(
        self, scheduler: "AbstractScheduler", settings: "SchedulerSettings"
    ) -> None:
        if not self.enabled:
            return

        ctx = JobContext(
            scheduler=scheduler,
            settings=settings,
            logger=logging.getLogger(f"app.scheduler.jobs.{self.id}"),
            correlation_id=uuid.uuid4(),
            started_at=datetime.now(),
        )

        self.before_run(ctx)
        try:
            if self.validate(ctx):
                self.execute(ctx)
                self.after_run(ctx)
                self.publish_events(ctx)
        except Exception as e:
            self.handle_failure(e, ctx)
            raise
