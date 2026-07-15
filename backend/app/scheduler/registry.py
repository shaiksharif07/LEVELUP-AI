from typing import List

from app.scheduler.jobs.base_job import AbstractJob


class JobRegistry:
    def __init__(self, jobs: List[AbstractJob]):
        self._jobs = jobs

    def get_all_jobs(self) -> List[AbstractJob]:
        return self._jobs
