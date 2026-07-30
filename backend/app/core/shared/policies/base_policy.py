"""Abstract base class for domain and security access policies."""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from app.core.shared.policies.access_decision import AccessDecision

TContext = TypeVar("TContext")
TRequest = TypeVar("TRequest")


class BasePolicy(ABC, Generic[TContext, TRequest]):
    """Abstract policy base pattern for rule evaluation."""

    @abstractmethod
    def evaluate(self, context: TContext, request: TRequest) -> AccessDecision:
        """Evaluate access given a domain context and requested action/item."""
        pass
