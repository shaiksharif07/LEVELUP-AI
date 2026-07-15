from app.scheduler.config import SchedulerSettings
from app.scheduler.jobs.daily_reset import DailyResetJob
from app.scheduler.jobs.monthly_reset import MonthlyResetJob
from app.scheduler.jobs.weekly_reset import WeeklyResetJob
from app.scheduler.registry import JobRegistry
from app.scheduler.scheduler import APSchedulerScheduler


class SchedulerBootstrap:
    def __init__(self) -> None:
        self._settings = SchedulerSettings()
        self._scheduler = APSchedulerScheduler(self._settings)
        self._registry = JobRegistry(
            jobs=[DailyResetJob(), WeeklyResetJob(), MonthlyResetJob()]
        )
        for job in self._registry.get_all_jobs():
            self._scheduler.register_job(job)

    @property
    def scheduler(self) -> APSchedulerScheduler:
        return self._scheduler

    def bootstrap(self) -> None:
        self._scheduler.start()

    def shutdown(self) -> None:
        self._scheduler.stop()
