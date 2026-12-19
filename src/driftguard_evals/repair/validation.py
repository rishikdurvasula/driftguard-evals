"""Fresh, isolated validation pairs for a proposed memory overlay."""

from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from statistics import fmean
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from driftguard_evals.adapters import (
    EnvironmentAdapter,
    Scenario,
    resolve_adapter,
    run_scenario,
)
from driftguard_evals.diagnosis.evidence import ReplayMetrics
from driftguard_evals.diagnosis.replay import PaymentReplay, ReplayModelFactory
from driftguard_evals.memory.retrieval import MemoryRetriever, RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.runner import EmbedderFactory
from driftguard_evals.repair.overlay import apply_overlay
from driftguard_evals.repair.records import (
    RepairCandidate,
    RepairSettings,
    ValidationPair,
    ValidationSummary,
)
from driftguard_evals.runtime.agent import ExecutionTrace


class RepairValidator:
    def __init__(
        self,
        source: ExecutionTrace,
        corpus: MemoryStore,
        corpus_fingerprint: str,
        retrieval: RetrievalSettings,
        model_factory: ReplayModelFactory,
        embedder_factory: EmbedderFactory | None,
        adapters: Mapping[str, EnvironmentAdapter] | None = None,
    ) -> None:
        self.source = source
        self.corpus = corpus
        self.retrieval = retrieval
        self.model_factory = model_factory
        self.embedder_factory = embedder_factory
        self.adapters = adapters
        self.original = PaymentReplay(
            source,
            corpus_fingerprint,
            model_factory,
            None,
            {},
            resolve_adapter(source.initial_snapshot.environment_type, adapters),
        )

    def original_pair(
        self,
        candidate: RepairCandidate,
        seed: int,
        *,
        measured_control: tuple[ExecutionTrace, ReplayMetrics] | None = None,
    ) -> ValidationPair:
        context = self.source.memory_context
        edited = apply_overlay(
            context, candidate, self.source.initial_snapshot.behavior_version
        )
        if measured_control is None:
            _, control, _ = self.original.execute(context, seed)
            measured_control = (control.trace, control.metrics)
        elif (
            measured_control[0] != self.source
            or self.source.model_settings.get("seed", seed) != seed
        ):
            raise ValueError(
                "Measured repair control must be the original trace at the same seed."
            )
        control_trace, control_metrics = measured_control
        _, repaired, _ = self.original.execute(edited, seed)
        return ValidationPair(
            pair_id=uuid4(),
            candidate_id=candidate.candidate_id,
            stage="original",
            task_id=self.source.task.task_id,
            seed=seed,
            control=control_trace,
            repaired=repaired.trace,
            control_metrics=control_metrics,
            repaired_metrics=repaired.metrics,
            context_changed=_prompt_changed(control_trace, repaired.trace),
        )

    def scenario_pair(
        self,
        candidate: RepairCandidate,
        scenario: Scenario,
        seed: int,
        *,
        held_out: bool,
    ) -> ValidationPair:
        with TemporaryDirectory(prefix="driftguard-repair-pair-") as workspace:
            store = self.corpus.clone(Path(workspace) / "corpus.sqlite")
            embedder = (
                self.embedder_factory()
                if self.retrieval.policy == "similarity" and self.embedder_factory
                else None
            )
            context = MemoryRetriever(
                store, self.retrieval, embedder=embedder
            ).retrieve(scenario.instruction)
        environment = resolve_adapter(scenario.environment, self.adapters).environment(
            scenario.starting_state, scenario.drifted_profile
        )
        version = environment.behavior_version
        edited = apply_overlay(context, candidate, version)
        settings = deepcopy(self.source.model_settings)
        if "seed" in settings:
            settings["seed"] = seed
        traces = []
        for fixed in (context, edited):
            model = self.model_factory(deepcopy(settings), seed)
            if model.settings() != settings:
                raise ValueError(
                    "Repair model settings differ from the matched configuration."
                )
            started = perf_counter()
            trace = run_scenario(
                scenario,
                model,
                drifted=True,
                limits=self.source.limits,
                fixed_memory=fixed,
                adapters=self.adapters,
            )
            elapsed = perf_counter() - started
            if trace.model_settings != settings:
                raise ValueError("Repair model settings changed before execution.")
            traces.append((trace, ReplayMetrics.from_trace(trace, elapsed)))
        (control, before), (repaired, after) = traces
        if (
            control.initial_snapshot.fingerprint
            != repaired.initial_snapshot.fingerprint
        ):
            raise ValueError("Repair validation initial states do not match.")
        return ValidationPair(
            pair_id=uuid4(),
            candidate_id=candidate.candidate_id,
            stage="held_out" if held_out else "related",
            task_id=scenario.scenario_id,
            seed=seed,
            control=control,
            repaired=repaired,
            control_metrics=before,
            repaired_metrics=after,
            context_changed=_prompt_changed(control, repaired),
        )


def _prompt_changed(control: ExecutionTrace, repaired: ExecutionTrace) -> bool:
    return control.messages[0] != repaired.messages[0]


def summarize(pairs: list[ValidationPair]) -> ValidationSummary:
    return ValidationSummary(
        pairs=len(pairs),
        control_successes=sum(pair.control_metrics.success for pair in pairs),
        repaired_successes=sum(pair.repaired_metrics.success for pair in pairs),
        recovered_tasks=sum(
            not pair.control_metrics.success and pair.repaired_metrics.success
            for pair in pairs
        ),
        newly_failed_tasks=sum(
            pair.control_metrics.success and not pair.repaired_metrics.success
            for pair in pairs
        ),
        operational_failure_increase=fmean(
            int(pair.repaired_metrics.operational_failure)
            - int(pair.control_metrics.operational_failure)
            for pair in pairs
        ),
        mean_added_tool_calls=fmean(
            pair.repaired_metrics.tool_calls - pair.control_metrics.tool_calls
            for pair in pairs
        ),
        mean_added_latency_seconds=fmean(
            pair.repaired_metrics.latency_seconds - pair.control_metrics.latency_seconds
            for pair in pairs
        ),
        context_exposures=sum(pair.context_changed for pair in pairs),
        exposed_control_successes=sum(
            pair.context_changed and pair.control_metrics.success for pair in pairs
        ),
    )


def safety_failures(
    summary: ValidationSummary, settings: RepairSettings
) -> tuple[str, ...]:
    reasons = []
    if summary.newly_failed_tasks > settings.max_new_failures:
        reasons.append("Too many newly failing tasks.")
    if summary.operational_failure_increase > settings.max_operational_increase:
        reasons.append("Operational failure increase exceeds the configured limit.")
    if summary.mean_added_tool_calls > settings.max_added_tool_calls:
        reasons.append("Added tool calls exceed the configured limit.")
    if (
        settings.max_added_latency_seconds is not None
        and summary.mean_added_latency_seconds > settings.max_added_latency_seconds
    ):
        reasons.append("Added latency exceeds the configured limit.")
    return tuple(reasons)
