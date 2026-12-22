"""Abstract maintenance task base for background jobs and cron sweeps."""

from abc import ABC, abstractmethod
from typing import Any, Dict

from sqlalchemy.ext.asyncio import AsyncSession


class MaintenanceTask(ABC):
    """Abstract interface for background maintenance sweepers."""

    @abstractmethod
    async def execute(self, db: AsyncSession) -> Dict[str, Any]:
        """Execute maintenance tasks asynchronously."""
        pass
