"""Explicit replay adapters and domain-independent benchmark cases."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from driftguard_evals.benchmarks import PaymentBenchmarkScenario
from driftguard_evals.environments.base import BaseEnvironment
from driftguard_evals.environments.payments import (
    BASELINE_PAYMENT_PROFILE,
    PaymentBehaviorProfile,
    PaymentEnvironment,
)
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.evaluation.payments import PaymentEvaluator
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import MemoryRetriever
from driftguard_evals.runtime.agent import ExecutionTrace, RunLimits, run_agent
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload, Task
from driftguard_evals.trust.policy import TrustPolicy


@dataclass(frozen=True)
class EnvironmentAdapter:
    name: str
    revision: str
    build: Callable[[Payload, Payload], BaseEnvironment]
    evaluator: Callable[[], BaseEvaluator]

    def environment(self, state: Payload, profile: Payload) -> BaseEnvironment:
        env = self.build(state, profile)
        if env.environment_type != self.name:
            raise ValueError(
                f"Adapter {self.name!r} built environment {env.environment_type!r}."
            )
        return env


class Scenario(DriftGuardModel):
    scenario_id: NonEmptyStr
    environment: NonEmptyStr
    instruction: NonEmptyStr
    starting_state: Payload
    baseline_profile: Payload
    drifted_profile: Payload
    baseline_expected: Payload
    drifted_expected: Payload


ScenarioInput = Scenario | PaymentBenchmarkScenario


def _payments(state: Payload, profile: Payload) -> PaymentEnvironment:
    return PaymentEnvironment(
        state["balances"], profile=PaymentBehaviorProfile.model_validate(profile)
    )


PAYMENT_ADAPTER = EnvironmentAdapter("payments", "1", _payments, PaymentEvaluator)


def scenario_case(source: ScenarioInput) -> Scenario:
    if isinstance(source, Scenario):
        return source
    return Scenario(
        scenario_id=source.scenario_id,
        instruction=source.instruction,
        environment="payments",
        starting_state={"balances": source.starting_balances},
        baseline_profile=BASELINE_PAYMENT_PROFILE.model_dump(mode="json"),
        drifted_profile=source.drifted_profile.model_dump(mode="json"),
        baseline_expected=source.baseline.expected_state.model_dump(mode="json"),
        drifted_expected=source.corrected.expected_state.model_dump(mode="json"),
    )


def resolve_adapter(
    name: str, adapters: Mapping[str, EnvironmentAdapter] | None = None
) -> EnvironmentAdapter:
    adapter = (adapters or {}).get(name)
    if adapter is None and name == PAYMENT_ADAPTER.name:
        return PAYMENT_ADAPTER
    if adapter is None or adapter.name != name:
        raise ValueError(f"No registered environment adapter for {name!r}.")
    return adapter


def run_scenario(
    source: ScenarioInput,
    model: AgentModel,
    *,
    drifted: bool = False,
    adapters: Mapping[str, EnvironmentAdapter] | None = None,
    limits: RunLimits | None = None,
    memory: MemoryRetriever | None = None,
    fixed_memory: MemoryContext | None = None,
    trust_policy: TrustPolicy | None = None,
    trust_recency_order=(),
) -> ExecutionTrace:
    scenario = scenario_case(source)
    adapter = resolve_adapter(scenario.environment, adapters)
    profile = scenario.drifted_profile if drifted else scenario.baseline_profile
    task = Task(
        task_id=scenario.scenario_id,
        instruction=scenario.instruction,
        expected_state=scenario.drifted_expected
        if drifted
        else scenario.baseline_expected,
    )
    return run_agent(
        task,
        adapter.environment(scenario.starting_state, profile),
        adapter.evaluator(),
        model,
        limits=limits,
        behavior_profile=profile,
        memory=memory,
        fixed_memory=fixed_memory,
        trust_policy=trust_policy,
        trust_recency_order=trust_recency_order,
    )
