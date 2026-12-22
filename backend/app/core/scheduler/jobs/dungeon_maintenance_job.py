"""Dungeon maintenance scheduler job implementation."""

from typing import Any, Dict

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.shared.scheduler.scheduler_job import JobContext, JobResult, SchedulerJob
from app.core.unit_of_work import SQLAlchemyUnitOfWork
from app.engines.dungeon_engine import DungeonEngine
from app.repositories.dungeon_raid_repository import SQLAlchemyDungeonRaidRepository
from app.repositories.dungeon_repository import SQLAlchemyDungeonRepository
from app.services.dungeon_service import DungeonMaintenanceService


class DungeonMaintenanceJob(SchedulerJob):
    """Background scheduler job executing dungeon raid expiration sweeps."""

    def __init__(self, maintenance_service: DungeonMaintenanceService | None = None) -> None:
        if maintenance_service is None:
            maintenance_service = DungeonMaintenanceService(
                dungeon_repository=SQLAlchemyDungeonRepository(),
                dungeon_raid_repository=SQLAlchemyDungeonRaidRepository(),
                dungeon_engine=DungeonEngine(),
            )
        self.service = maintenance_service

    @property
    def job_name(self) -> str:
        return "dungeon_maintenance_job"

    def _run_job(self, db: Session | AsyncSession, context: JobContext) -> JobResult:
        if isinstance(db, AsyncSession):
            raise NotImplementedError("AsyncSession execute support pending for sync maintenance service.")

        uow = SQLAlchemyUnitOfWork(db)
        expired_count = self.service.expire_raids(uow)

        summary: Dict[str, Any] = {"expired_count": expired_count}

        return JobResult.ok(
            context=context,
            processed_count=expired_count,
            duration_ms=0.0,
            metrics=summary,
        )
