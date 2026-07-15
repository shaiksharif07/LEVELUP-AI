from typing import Any, Dict

from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority


class MonthlyResetJob(AbstractJob):
    id = "monthly_reset"
    name = "Monthly Reset Job"
    description = "Handles monthly resets and rank recalculations."
    enabled = True
    max_retries = 3
    retry_delay_seconds = 60
    version = "1.0"
    priority = JobPriority.NORMAL
    tags = ["monthly", "ranks", "maintenance"]

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        cron = getattr(settings, "monthly_reset_cron", "0 0 1 * *")
        return {"trigger": "crontab", "expr": cron}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        pass

    def publish_events(self, ctx: JobContext) -> None:
        pass
