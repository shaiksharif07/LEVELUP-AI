from app.core.config import settings
from app.scheduler.config import SchedulerSettings
from app.scheduler.jobs.base_job import AbstractJob
from app.scheduler.jobs.daily_reset import DailyResetJob
from app.scheduler.jobs.guild_invitation_expiration import GuildInvitationExpirationJob
from app.scheduler.jobs.monthly_reset import MonthlyResetJob
from app.scheduler.jobs.outbox_relay import OutboxRelayJob
from app.scheduler.jobs.quest_expiration import QuestExpirationJob
from app.scheduler.jobs.trade_expiration import TradeExpirationJob
from app.scheduler.jobs.weekly_reset import WeeklyResetJob
from app.scheduler.registry import JobRegistry
from app.scheduler.scheduler import APSchedulerScheduler


class SchedulerBootstrap:
    def __init__(self, outbox_enabled: bool | None = None) -> None:
        self._settings = SchedulerSettings()
        self._scheduler = APSchedulerScheduler(self._settings)
        jobs: list[AbstractJob] = [
            DailyResetJob(),
            WeeklyResetJob(),
            MonthlyResetJob(),
            TradeExpirationJob(),
            GuildInvitationExpirationJob(),
            QuestExpirationJob(),
        ]
        enable_outbox = (
            settings.OUTBOX_ENABLED if outbox_enabled is None else outbox_enabled
        )
        if enable_outbox:
            jobs.append(OutboxRelayJob())
        self._registry = JobRegistry(jobs=jobs)
        for job in self._registry.get_all_jobs():
            self._scheduler.register_job(job)

    @property
    def scheduler(self) -> APSchedulerScheduler:
        return self._scheduler

    def bootstrap(self) -> None:
        self._scheduler.start()

    def shutdown(self) -> None:
        self._scheduler.stop()
