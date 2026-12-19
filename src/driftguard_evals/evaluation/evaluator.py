from abc import ABC, abstractmethod

from driftguard_evals.schemas import Outcome, Payload, Task


class BaseEvaluator(ABC):
    """Independent verification of agent task correctness."""

    @abstractmethod
    def evaluate(
        self,
        task: Task,
        state: Payload,
    ) -> Outcome:
        """Evaluate whether the observed state satisfies the task."""
        ...
