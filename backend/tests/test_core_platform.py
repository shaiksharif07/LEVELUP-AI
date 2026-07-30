"""Unit tests for Core Platform Shared Kernel abstractions."""

from unittest.mock import MagicMock


from app.core.shared.results.engine_result import EngineResult
from app.core.shared.policies.access_decision import AccessDecision
from app.core.shared.policies.base_policy import BasePolicy
from app.core.shared.common.reward_context import RewardContext
from app.core.shared.events.domain_event_collector import DomainEventCollector
from app.core.shared.scheduler.scheduler_job import JobContext, JobResult, SchedulerJob
from app.core.shared.uow.unit_of_work import UnitOfWork


def test_engine_result_ok():
    result = EngineResult.ok(data="test_data", events=["event1", "event2"])
    assert result.success is True
    assert result.data == "test_data"
    assert result.errors == []
    assert result.primary_error is None
    assert len(result.events) == 2


def test_engine_result_fail():
    result = EngineResult.fail(error="Primary error", code="ERR_01", errors=["Secondary error"])
    assert result.success is False
    assert result.data is None
    assert result.primary_error == "Primary error"
    assert result.error_code == "ERR_01"
    assert len(result.errors) == 2


def test_access_decision_allow_deny():
    allow = AccessDecision.allow(reason="Allowed access", metadata={"key": "val"})
    assert allow.granted is True
    assert allow.reason == "Allowed access"
    assert allow.metadata == {"key": "val"}

    deny = AccessDecision.deny(reason="Denied access", code="NO_ACCESS")
    assert deny.granted is False
    assert deny.code == "NO_ACCESS"


class DummyPolicy(BasePolicy[str, int]):
    def evaluate(self, context: str, request: int) -> AccessDecision:
        if request > 10:
            return AccessDecision.allow(reason="Valid threshold")
        return AccessDecision.deny(reason="Value too low", code="BELOW_THRESHOLD")


def test_base_policy_evaluation():
    policy = DummyPolicy()
    assert policy.evaluate("ctx", 15).granted is True
    assert policy.evaluate("ctx", 5).granted is False


def test_reward_context_model():
    rc = RewardContext(source="dungeon", streak_multiplier=1.25, difficulty_multiplier=1.6)
    assert rc.source == "dungeon"
    assert rc.streak_multiplier == 1.25
    assert rc.difficulty_multiplier == 1.6


def test_domain_event_collector():
    collector = DomainEventCollector()
    collector.collect("event_1")
    collector.collect_many(["event_2", "event_3"])

    assert len(collector.events) == 3
    cleared = collector.clear()
    assert len(cleared) == 3
    assert len(collector.events) == 0


class DummySchedulerJob(SchedulerJob):
    @property
    def job_name(self) -> str:
        return "dummy_job"

    def _run_job(self, db, context: JobContext) -> JobResult:
        if context.parameters.get("fail"):
            raise RuntimeError("Job execution error")
        return JobResult.ok(context=context, processed_count=5, duration_ms=10.0)


def test_scheduler_job_success_and_failure():
    job = DummySchedulerJob()
    mock_db = MagicMock()

    res_ok = job.run(mock_db, parameters={"fail": False})
    assert res_ok.success is True
    assert res_ok.processed_count == 5
    assert res_ok.duration_ms > 0

    res_fail = job.run(mock_db, parameters={"fail": True})
    assert res_fail.success is False
    assert "Job execution error" in (res_fail.error_message or "")


def test_unit_of_work_lifecycle():
    mock_db = MagicMock()
    collector = DomainEventCollector()
    uow = UnitOfWork(db=mock_db, event_collector=collector)

    with uow:
        uow.collect_event("staged_event")
        mock_db.add("mock_entity")

    mock_db.commit.assert_called_once()
