"""Scheduled interval job that expires past-due PENDING guild invitations (Sprint 7 Module 4)."""

from typing import Any, Dict

from app.core.database import SessionLocal
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.scheduler.jobs.base_job import AbstractJob, JobContext, JobPriority
from app.services.guild_service import GuildService


class GuildInvitationExpirationJob(AbstractJob):
    id = "guild_invitation_expiration"
    name = "Guild Invitation Expiration Job"
    description = (
        "Transitions past-due PENDING guild invitations to EXPIRED atomically."
    )
    enabled = True
    max_retries = 1
    retry_delay_seconds = 10
    version = "1.0"
    priority = JobPriority.NORMAL
    tags = ["guilds", "social", "expiration"]

    def __init__(self, guild_service: GuildService | None = None) -> None:
        self._guild_service = guild_service or GuildService()

    def get_trigger(self, settings: Any) -> Dict[str, Any]:
        seconds = int(getattr(settings, "guild_invite_expiration_poll_seconds", 60))
        return {"trigger": "interval", "seconds": max(1, seconds)}

    def validate(self, ctx: JobContext) -> bool:
        return True

    def execute(self, ctx: JobContext) -> None:
        batch_size = int(getattr(ctx.settings, "guild_invite_expiration_batch_size", 100))
        with SessionLocal() as db:
            expired_count = self._guild_service.expire_due_invitations(
                SQLAlchemyUnitOfWork(db), limit=batch_size
            )
        if expired_count > 0:
            ctx.logger.info(
                "Guild invitation expiration cycle completed.",
                extra={"component": "guild_invitation_expiration", "expired_count": expired_count},
            )

    def publish_events(self, ctx: JobContext) -> None:
        pass
