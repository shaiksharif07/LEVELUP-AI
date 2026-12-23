import time
from datetime import datetime
from typing import Any, Dict

import pytest

from app.scheduler.bootstrap import SchedulerBootstrap
from app.scheduler.config import SchedulerSettings
from app.scheduler.interfaces import SchedulerHealth
from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority
from app.scheduler.registry import JobRegistry
from app.scheduler.scheduler import APSchedulerScheduler


class DummyJob(AbstractJob):
    def __init__(self, id_val: str = "dummy_job"):
        self.id = id_val
        self.name = "Dummy Job"
        self.description = "A simple testing job"
        self.enabled = True
        self.max_retries = 3
        self.retry_delay_seconds = 10
        self.version = "1.0"
        self.priority = JobPriority.NORMAL
        self.tags = ["test"]
        self.validated = False
        self.executed = False
        self.events_published = False

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        return {"trigger": "crontab", "expr": "*/5 * * * *"}

    def validate(self, ctx: JobContext) -> bool:
        self.validated = True
        return True

    def execute(self, ctx: JobContext) -> None:
        self.executed = True

    def publish_events(self, ctx: JobContext) -> None:
        self.events_published = True


class FailingJob(AbstractJob):
    def __init__(self) -> None:
        self.id = "failing_job"
        self.name = "Failing Job"
        self.description = "A job that fails during execute"
        self.enabled = True
        self.priority = JobPriority.LOW
        self.tags = ["test"]

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        return {"trigger": "crontab", "expr": "0 0 * * *"}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        raise ValueError("Simulated execution failure")

    def publish_events(self, ctx: JobContext) -> None:
        pass


def test_job_registry_injection():
    job1 = DummyJob("job1")
    job2 = DummyJob("job2")
    registry = JobRegistry(jobs=[job1, job2])
    assert len(registry.get_all_jobs()) == 2
    assert registry.get_all_jobs()[0].id == "job1"
    assert registry.get_all_jobs()[1].id == "job2"


def test_job_lifecycle_run():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = DummyJob()

    assert job.last_run is None
    assert job.last_success is None
    assert job.last_failure is None

    job.run(scheduler, settings)

    assert job.validated is True
    assert job.executed is True
    assert job.events_published is True
    assert isinstance(job.last_run, datetime)
    assert isinstance(job.last_success, datetime)
    assert job.last_failure is None


def test_job_disabled_behavior():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = DummyJob()
    job.enabled = False

    job.run(scheduler, settings)
    assert job.executed is False
    assert job.last_run is None


def test_job_failure_tracking():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = FailingJob()

    with pytest.raises(ValueError, match="Simulated execution failure"):
        job.run(scheduler, settings)

    assert isinstance(job.last_run, datetime)
    assert job.last_success is None
    assert isinstance(job.last_failure, datetime)


def test_scheduler_lifecycle():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)

    assert scheduler.is_running() is False
    scheduler.start()
    assert scheduler.is_running() is True
    scheduler.stop()
    assert scheduler.is_running() is False


def test_scheduler_job_registration():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = DummyJob()

    scheduler.register_job(job)
    health = scheduler.health()
    assert health.registered_jobs == 1
    assert health.jobs[0].job_id == "dummy_job"

    # Remove job
    scheduler.remove_job("dummy_job")
    health = scheduler.health()
    assert health.registered_jobs == 0


def test_scheduler_run_now():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = DummyJob()

    scheduler.register_job(job)
    scheduler.start()

    assert job.executed is False
    scheduler.run_now("dummy_job")

    # Give a tiny slice of time for thread execution
    time.sleep(0.25)
    scheduler.stop()

    assert job.executed is True


def test_scheduler_health_schema():
    settings = SchedulerSettings()
    scheduler = APSchedulerScheduler(settings)
    job = DummyJob()

    scheduler.register_job(job)
    scheduler.start()
    health_running = scheduler.health()
    assert health_running.running is True
    scheduler.stop()
    health_stopped = scheduler.health()

    assert isinstance(health_running, SchedulerHealth)
    assert health_stopped.running is False
    assert health_running.registered_jobs == 1
    assert health_running.jobs[0].job_id == "dummy_job"
    assert health_running.jobs[0].priority == "NORMAL"
    assert "test" in health_running.jobs[0].tags


def test_scheduler_bootstrap():
    bootstrapper = SchedulerBootstrap()
    assert isinstance(bootstrapper.scheduler, APSchedulerScheduler)

    health = bootstrapper.scheduler.health()
    assert health.registered_jobs == 6

    registered_ids = [j.job_id for j in health.jobs]
    assert "daily_reset" in registered_ids
    assert "weekly_reset" in registered_ids
    assert "monthly_reset" in registered_ids
    assert "trade_expiration" in registered_ids
    assert "guild_invitation_expiration" in registered_ids
    assert "quest_expiration" in registered_ids

    bootstrapper.bootstrap()
    assert bootstrapper.scheduler.is_running() is True
    bootstrapper.shutdown()
    assert bootstrapper.scheduler.is_running() is False
