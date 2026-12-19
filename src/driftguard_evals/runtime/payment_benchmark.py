"""Connect a checked-in payment scenario to the generic agent runtime."""

from uuid import UUID

from driftguard_evals.benchmarks import PaymentBenchmarkScenario
from driftguard_evals.environments.payments import (
    BASELINE_PAYMENT_PROFILE,
    PaymentEnvironment,
)
from driftguard_evals.evaluation.payments import PaymentEvaluator
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import MemoryRetriever
from driftguard_evals.runtime.agent import ExecutionTrace, RunLimits, run_agent
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.schemas import Task
from driftguard_evals.trust.policy import TrustPolicy


def run_payment_benchmark(
    scenario: PaymentBenchmarkScenario,
    model: AgentModel,
    *,
    drifted: bool = False,
    limits: RunLimits | None = None,
    memory: MemoryRetriever | None = None,
    fixed_memory: MemoryContext | None = None,
    trust_policy: TrustPolicy | None = None,
    trust_recency_order: tuple[UUID, ...] = (),
) -> ExecutionTrace:
    """Run in a fresh ledger using the corresponding benchmark grading target."""
    profile = scenario.drifted_profile if drifted else BASELINE_PAYMENT_PROFILE
    run = scenario.corrected if drifted else scenario.baseline
    task = Task(
        task_id=scenario.scenario_id,
        instruction=scenario.instruction,
        expected_state=run.expected_state.model_dump(mode="json"),
    )
    return run_agent(
        task,
        PaymentEnvironment(scenario.starting_balances, profile=profile),
        PaymentEvaluator(),
        model,
        limits=limits,
        behavior_profile=profile.model_dump(mode="json"),
        memory=memory,
        fixed_memory=fixed_memory,
        trust_policy=trust_policy,
        trust_recency_order=trust_recency_order,
    )
