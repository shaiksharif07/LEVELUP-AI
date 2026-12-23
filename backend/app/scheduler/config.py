from pydantic_settings import BaseSettings, SettingsConfigDict


class SchedulerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCHEDULER_")

    timezone: str = "UTC"
    daily_reset_cron: str = "0 0 * * *"
    weekly_reset_cron: str = "0 0 * * 0"
    monthly_reset_cron: str = "0 0 1 * *"
    max_workers: int = 5
    coalesce_jobs: bool = True
    misfire_grace_seconds: int = 60
    archive_after_days: int = 30
    outbox_poll_seconds: int = 5
    outbox_batch_size: int = 50
    outbox_lease_seconds: int = 60
    trade_expiration_poll_seconds: int = 60
    trade_expiration_batch_size: int = 100
    guild_invite_expiration_poll_seconds: int = 60
    guild_invite_expiration_batch_size: int = 100
    quest_expiration_poll_seconds: int = 60
    quest_expiration_batch_size: int = 100
