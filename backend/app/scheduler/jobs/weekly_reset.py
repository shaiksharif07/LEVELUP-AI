from typing import Any, Dict

from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority


class WeeklyResetJob(AbstractJob):
    id = "weekly_reset"
    name = "Weekly Reset Job"
    description = "Handles weekly resets and event rewards."
    enabled = True
    max_retries = 3
    retry_delay_seconds = 60
    version = "1.0"
    priority = JobPriority.NORMAL
    tags = ["weekly", "rewards", "maintenance"]

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        cron = getattr(settings, "weekly_reset_cron", "0 0 * * 0")
        return {"trigger": "crontab", "expr": cron}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        pass

    def publish_events(self, ctx: JobContext) -> None:
        pass
