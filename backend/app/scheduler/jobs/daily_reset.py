from typing import Any, Dict

from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority


class DailyResetJob(AbstractJob):
    id = "daily_reset"
    name = "Daily Reset Job"
    description = (
        "Handles quest expirations, daily quest generation, and streaks reset."
    )
    enabled = True
    max_retries = 3
    retry_delay_seconds = 60
    version = "1.0"
    priority = JobPriority.HIGH
    tags = ["daily", "quests", "maintenance"]

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        cron = getattr(settings, "daily_reset_cron", "0 0 * * *")
        return {"trigger": "crontab", "expr": cron}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        pass

    def publish_events(self, ctx: JobContext) -> None:
        pass
