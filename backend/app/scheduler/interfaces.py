from abc import ABC, abstractmethod
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel

from app.scheduler.jobs.base_job import AbstractJob


class JobRunInfo(BaseModel):
    job_id: str
    name: str
    last_run: Optional[datetime]
    last_success: Optional[datetime]
    last_failure: Optional[datetime]
    next_run_time: Optional[datetime]
    priority: str
    tags: List[str]


class SchedulerHealth(BaseModel):
    running: bool
    registered_jobs: int
    running_jobs: int
    failed_jobs: int
    next_global_run: Optional[datetime]
    scheduler_version: str
    timezone: str
    started_at: Optional[datetime]
    jobs: List[JobRunInfo]


class AbstractScheduler(ABC):
    @abstractmethod
    def start(self) -> None:
        pass

    @abstractmethod
    def stop(self) -> None:
        pass

    @abstractmethod
    def is_running(self) -> bool:
        pass

    @abstractmethod
    def register_job(self, job: AbstractJob) -> None:
        pass

    @abstractmethod
    def remove_job(self, job_id: str) -> None:
        pass

    @abstractmethod
    def run_now(self, job_id: str) -> None:
        pass

    @abstractmethod
    def health(self) -> SchedulerHealth:
        pass
