"""Offline downstream comparisons over matched payment tasks and memory corpora."""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from time import perf_counter

from driftguard_evals.adapters import (
    EnvironmentAdapter,
    ScenarioInput,
    resolve_adapter,
    run_scenario,
    scenario_case,
)
from driftguard_evals.diagnosis.evidence import ReplayMetrics
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import (
    Embedder,
    MemoryRetriever,
    RetrievalSettings,
)
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.repair.overlay import apply_overlay
from driftguard_evals.repair.records import RepairCandidate
from driftguard_evals.runtime.agent import ExecutionTrace, RunLimits
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.schemas import DriftGuardModel
from driftguard_evals.trust.policy import TrustPolicy, TrustSettings

EvaluationModelFactory = Callable[[str, int], AgentModel]


class PolicyEvaluation(DriftGuardModel):
    trials: int
    task_success_rate: float
    regression_recovery_rate: float | None
    newly_failed_tasks: int
    harmful_filtering_runs: int
    revalidation_requests: int
    suppressed_episodes: int
    mean_tool_calls: float
    mean_latency_seconds: float
    model_calls: int = 0
    operational_failure_rate: float = 0
    traces: tuple[ExecutionTrace, ...]


def compare_policies(
    scenarios: Sequence[ScenarioInput],
    seed_corpus: MemoryStore,
    model_factory: EvaluationModelFactory,
    *,
    learned: Mapping[str, TrustPolicy] | None = None,
    embedder_factory: Callable[[], Embedder] | None = None,
    seed: int = 42,
    repetitions: int = 1,
    adapters: Mapping[str, EnvironmentAdapter] | None = None,
    overlays: Mapping[str, RepairCandidate] | None = None,
    limits: RunLimits | None = None,
) -> dict[str, PolicyEvaluation]:
    """Compare all policies against unchanged recency controls on drifted tasks."""
    if (
        not scenarios
        or repetitions < 1
        or len({scenario.scenario_id for scenario in scenarios}) != len(scenarios)
    ):
        raise ValueError("Supply unique scenarios and at least one repetition.")
    policies: dict[str, tuple[RetrievalSettings, TrustPolicy | None]] = {
        "memoryless": (RetrievalSettings(), None),
        "recency": (RetrievalSettings(policy="recency"), None),
        "contract_rules": (
            RetrievalSettings(policy="recency"),
            TrustPolicy(name="contract_rules"),
        ),
    }
    if embedder_factory is not None:
        policies["similarity"] = (RetrievalSettings(policy="similarity"), None)
    policies["version_aware"] = (
        RetrievalSettings(policy="recency"),
        TrustPolicy(settings=TrustSettings(version_aware=True), name="version_aware"),
    )
    for name, policy in (learned or {}).items():
        if name in policies:
            raise ValueError(f"Duplicate evaluation policy: {name}")
        policies[name] = (RetrievalSettings(policy="recency"), policy)
    for name in overlays or {}:
        if name in policies:
            raise ValueError(f"Duplicate evaluation policy: {name}")
        policies[name] = (RetrievalSettings(policy="recency"), None)
    results: dict[str, list[tuple[ExecutionTrace, ReplayMetrics]]] = {
        name: [] for name in policies
    }
    with TemporaryDirectory(prefix="driftguard-trust-eval-") as temporary:
        directory = Path(temporary)
        frozen = seed_corpus.clone(directory / "seed.sqlite")
        recency = tuple(episode.memory_id for episode in frozen.list())
        for task_index, source in enumerate(scenarios):
            scenario = scenario_case(source)
            for repetition in range(repetitions):
                matched_inputs = None
                for index, (name, (settings, trust)) in enumerate(policies.items()):
                    with TemporaryDirectory(dir=directory) as workspace:
                        corpus = frozen.clone(
                            Path(workspace) / f"{task_index}-{index}.sqlite"
                        )
                        model = model_factory(scenario.scenario_id, seed + repetition)
                        started = perf_counter()
                        context: MemoryContext = MemoryRetriever(
                            corpus,
                            settings,
                            embedder=embedder_factory()
                            if settings.policy == "similarity" and embedder_factory
                            else None,
                        ).retrieve(scenario.instruction)
                        if overlays and name in overlays:
                            version = (
                                resolve_adapter(scenario.environment, adapters)
                                .environment(
                                    scenario.starting_state,
                                    scenario.drifted_profile,
                                )
                                .behavior_version
                            )
                            context = apply_overlay(context, overlays[name], version)
                        trace = run_scenario(
                            scenario,
                            model,
                            limits=limits,
                            drifted=True,
                            fixed_memory=context,
                            trust_policy=trust,
                            trust_recency_order=recency,
                            adapters=adapters,
                        )
                        measurements = ReplayMetrics.from_trace(
                            trace, perf_counter() - started
                        )
                    inputs = (trace.model_settings, trace.initial_snapshot.fingerprint)
                    if matched_inputs is not None and inputs != matched_inputs:
                        raise ValueError(
                            "Policy comparison arms did not start from equivalent configurations."
                        )
                    matched_inputs = inputs
                    results[name].append((trace, measurements))

    reference = [metrics for _, metrics in results["recency"]]
    reference_traces = [trace for trace, _ in results["recency"]]
    report = {}
    for name, entries in results.items():
        traces, metrics = zip(*entries, strict=True)
        pairs = tuple(zip(reference, metrics, strict=True))
        failures = sum(not before.success for before in reference)
        decisions = [
            decision
            for trace in traces
            if trace.trust
            for decision in trace.trust.decisions
        ]
        exclusions = [
            len(
                {episode.memory_id for episode in original.memory_context.episodes}
                - {episode.memory_id for episode in paired.memory_context.episodes}
            )
            if name in (overlays or {}) or paired.trust is not None
            else 0
            for original, paired in zip(reference_traces, traces, strict=True)
        ]
        report[name] = PolicyEvaluation(
            trials=len(entries),
            task_success_rate=fmean(item.success for item in metrics),
            regression_recovery_rate=sum(
                not before.success and after.success for before, after in pairs
            )
            / failures
            if failures
            else None,
            newly_failed_tasks=sum(
                before.success and not after.success for before, after in pairs
            ),
            harmful_filtering_runs=sum(
                before.success and not after.success and removed > 0
                for (before, after), removed in zip(pairs, exclusions, strict=True)
            ),
            revalidation_requests=sum(
                decision.action == "revalidate" for decision in decisions
            ),
            suppressed_episodes=sum(exclusions),
            mean_tool_calls=fmean(item.tool_calls for item in metrics),
            mean_latency_seconds=fmean(item.latency_seconds for item in metrics),
            model_calls=sum(trace.model_calls or 0 for trace in traces),
            operational_failure_rate=fmean(
                item.operational_failure for item in metrics
            ),
            traces=traces,
        )
    return report
