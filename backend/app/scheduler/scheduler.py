import logging
from datetime import datetime
from typing import Dict, List, Optional

from apscheduler.executors.pool import ThreadPoolExecutor
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.scheduler.config import SchedulerSettings
from app.scheduler.interfaces import AbstractScheduler, JobRunInfo, SchedulerHealth
from app.scheduler.jobs.base_job import AbstractJob

logger = logging.getLogger(__name__)


class APSchedulerScheduler(AbstractScheduler):
    def __init__(self, settings: SchedulerSettings):
        self.settings = settings
        executors = {"default": ThreadPoolExecutor(max_workers=settings.max_workers)}
        job_defaults = {
            "coalesce": settings.coalesce_jobs,
            "max_instances": 1,
            "misfire_grace_time": settings.misfire_grace_seconds,
        }
        self._scheduler = BackgroundScheduler(
            executors=executors,
            job_defaults=job_defaults,
            timezone=settings.timezone,
        )
        self._registered_jobs: Dict[str, AbstractJob] = {}
        self._started_at: Optional[datetime] = None

    def start(self) -> None:
        if not self._scheduler.running:
            self._scheduler.start()
            self._started_at = datetime.now()
            logger.info(
                "Scheduler started",
                extra={
                    "component": "scheduler",
                    "job_count": len(self._registered_jobs),
                },
            )

    def stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.shutdown()
            logger.info(
                "Scheduler stopped",
                extra={
                    "component": "scheduler",
                },
            )

    def is_running(self) -> bool:
        return self._scheduler.running

    def register_job(self, job: AbstractJob) -> None:
        job_id = job.id
        trigger_config = job.get_trigger(self.settings)
        trigger_type = trigger_config.get("trigger")

        if trigger_type == "crontab":
            trigger = CronTrigger.from_crontab(
                trigger_config["expr"], timezone=self.settings.timezone
            )
        elif trigger_type == "interval":
            trigger = IntervalTrigger(
                seconds=int(trigger_config["seconds"]),
                timezone=self.settings.timezone,
            )
        else:
            raise ValueError(f"Unsupported trigger type: {trigger_type}")

        self._scheduler.add_job(
            job.run,
            trigger=trigger,
            args=[self, self.settings],
            id=job_id,
            replace_existing=True,
        )
        self._registered_jobs[job_id] = job
        logger.info(
            f"Job '{job_id}' registered successfully.",
            extra={
                "component": "scheduler",
                "job_id": job_id,
                "priority": job.priority.value,
            },
        )

    def remove_job(self, job_id: str) -> None:
        if job_id in self._registered_jobs:
            self._scheduler.remove_job(job_id)
            del self._registered_jobs[job_id]
            logger.info(
                f"Job '{job_id}' removed.",
                extra={
                    "component": "scheduler",
                    "job_id": job_id,
                },
            )

    def run_now(self, job_id: str) -> None:
        if job_id in self._registered_jobs:
            job = self._registered_jobs[job_id]
            self._scheduler.add_job(
                job.run,
                args=[self, self.settings],
                id=f"{job_id}_manual_{datetime.now().timestamp()}",
                trigger="date",
            )
            logger.info(
                f"Job '{job_id}' triggered manually.",
                extra={
                    "component": "scheduler",
                    "job_id": job_id,
                },
            )

    def health(self) -> SchedulerHealth:
        running = self.is_running()
        jobs_info: List[JobRunInfo] = []
        running_jobs = 0
        failed_jobs = 0
        next_global_run: Optional[datetime] = None

        for job_id, job in self._registered_jobs.items():
            next_run_time: Optional[datetime] = None
            aps_job = self._scheduler.get_job(job_id)
            if aps_job:
                next_run_time = getattr(aps_job, "next_run_time", None)
                if next_run_time:
                    if next_global_run is None or next_run_time < next_global_run:
                        next_global_run = next_run_time

            # In-memory execution checks
            if job.last_failure:
                if not job.last_success or job.last_failure > job.last_success:
                    failed_jobs += 1

            if job.last_run:
                # If running: started but neither success nor failure occurred after starting
                is_success_after_start = (
                    job.last_success and job.last_success >= job.last_run
                )
                is_failure_after_start = (
                    job.last_failure and job.last_failure >= job.last_run
                )
                if not is_success_after_start and not is_failure_after_start:
                    running_jobs += 1

            jobs_info.append(
                JobRunInfo(
                    job_id=job.id,
                    name=job.name,
                    last_run=job.last_run,
                    last_success=job.last_success,
                    last_failure=job.last_failure,
                    next_run_time=next_run_time,
                    priority=job.priority.value,
                    tags=job.tags,
                )
            )

        import app

        return SchedulerHealth(
            running=running,
            registered_jobs=len(self._registered_jobs),
            running_jobs=running_jobs,
            failed_jobs=failed_jobs,
            next_global_run=next_global_run,
            scheduler_version=getattr(app, "__version__", "1.0"),
            timezone=self.settings.timezone,
            started_at=self._started_at,
            jobs=jobs_info,
        )
