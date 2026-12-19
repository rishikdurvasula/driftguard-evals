"""Versioned diagnosis records and matched intervention effect estimates."""

from math import log, sqrt
from statistics import fmean
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from driftguard_evals.memory.records import MemoryEpisode
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import ToolMessage
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, SchemaVersion

Unit = Annotated[float, Field(ge=0, le=1)]
Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class ScoreWeights(DriftGuardModel):
    success: Nonnegative = 0.70
    operational: Nonnegative = 0.15
    semantic: Nonnegative = 0.10
    efficiency: Nonnegative = 0.05

    @model_validator(mode="after")
    def prioritize_success(self) -> "ScoreWeights":
        if self.success <= self.operational + self.semantic + self.efficiency:
            raise ValueError(
                "Task success must outweigh the other score components combined."
            )
        return self


class DiagnosisSettings(DriftGuardModel):
    exhaustive_limit: SchemaVersion = 4
    max_candidates: SchemaVersion = 12
    max_replays: Annotated[int, Field(strict=True, ge=2)] = 48
    min_pairs: SchemaVersion = 1
    max_pairs: SchemaVersion = 4
    split_score: Unit = 0.05
    continue_score: Unit = 0.05
    min_independent_pairs: SchemaVersion = 8
    alpha: Annotated[float, Field(gt=0, lt=1)] = 0.05
    weights: ScoreWeights = Field(default_factory=ScoreWeights)

    @model_validator(mode="after")
    def check_limits(self) -> "DiagnosisSettings":
        if self.max_pairs < self.min_pairs:
            raise ValueError("max_pairs must be at least min_pairs.")
        return self


class Intervention(DriftGuardModel):
    kind: Literal["remove", "replace"]
    episode_ids: Annotated[tuple[UUID, ...], Field(min_length=1)]
    replacement: MemoryEpisode | None = None

    @model_validator(mode="after")
    def check_targets(self) -> "Intervention":
        if len(set(self.episode_ids)) != len(self.episode_ids):
            raise ValueError("Intervention targets must be unique.")
        if self.kind == "replace":
            if len(self.episode_ids) != 1 or self.replacement is None:
                raise ValueError("Replace one episode with one explicit replacement.")
        elif self.replacement is not None:
            raise ValueError("Removal cannot supply a replacement.")
        return self


class ReplayMetrics(DriftGuardModel):
    success: bool
    operational_failure: bool
    semantic_failure: bool
    tool_calls: int
    tool_failures: int
    latency_seconds: Nonnegative

    @classmethod
    def from_trace(
        cls, trace: ExecutionTrace, latency_seconds: float
    ) -> "ReplayMetrics":
        results = [
            message.result
            for message in trace.messages
            if isinstance(message, ToolMessage)
        ]
        failures = sum(not result.success for result in results)
        completed = trace.termination_reason == "completed"
        return cls(
            success=trace.outcome.success,
            operational_failure=bool(failures) or not completed,
            semantic_failure=completed
            and not trace.outcome.success
            and bool(results)
            and not failures,
            tool_calls=len(results),
            tool_failures=failures,
            latency_seconds=latency_seconds,
        )


class ReplayExecution(DriftGuardModel):
    replay_id: UUID
    configuration_fingerprint: NonEmptyStr
    trace: ExecutionTrace
    metrics: ReplayMetrics


class ReplayReference(DriftGuardModel):
    replay_id: UUID
    configuration_fingerprint: NonEmptyStr
    cache_hit: bool


class ReplayPair(DriftGuardModel):
    seed: int
    control: ReplayReference
    intervention: ReplayReference
    independent_unit: NonEmptyStr | None = None
    control_reproduced_original: bool


class ArmAverages(DriftGuardModel):
    success_rate: float
    operational_failure_rate: float
    semantic_failure_rate: float
    mean_tool_calls: float
    mean_tool_failures: float
    mean_latency_seconds: float


class Effects(DriftGuardModel):
    control: ArmAverages
    intervention: ArmAverages
    success_gain: float
    operational_failure_reduction: float
    semantic_failure_reduction: float
    normalized_tool_call_reduction: float
    latency_seconds_reduction: float
    composite_score: float
    independent_pairs: int
    success_gain_interval: tuple[float, float] | None = None


class InterventionEvidence(DriftGuardModel):
    intervention: Intervention
    pairs: tuple[ReplayPair, ...]
    effects: Effects


class AllocationDecision(DriftGuardModel):
    intervention: Intervention
    action: Literal["pilot", "extend", "split", "prune", "skip_budget"]
    paired_trials: int
    score: float | None = None


class EpisodeEvidence(DriftGuardModel):
    episode_id: UUID
    single_intervention_rank: int
    success_gain: float
    composite_score: float
    intervention: Intervention


DiagnosisReason = Literal[
    "missing_snapshots",
    "unsupported_intervention",
    "replay_mismatch",
    "non_reproducing_failure",
    "generation_failure",
    "insufficient_budget",
    "unsupported_attribution",
    "supported_individual",
    "supported_joint",
    "successful_source",
    "operational_failure",
    "pair_limit",
]


class ReplayCost(DriftGuardModel):
    logical_evaluations: int
    replay_slots: int
    agent_executions: int
    model_requests: int | None
    cache_hits: int
    reused_controls: int
    singleton_evaluations: int
    pairwise_evaluations: int
    budget_exclusions: int


class RemovalFindings(DriftGuardModel):
    pair_limit: int
    reasons: tuple[DiagnosisReason, ...]
    exact_failure_control: bool
    individual: tuple[UUID, ...]
    joint: tuple[tuple[UUID, UUID], ...]
    excluded_by_cap: int
    cost: ReplayCost


class DiagnosisReport(DriftGuardModel):
    report_version: Literal[1] = 1
    diagnosis_id: UUID
    experiment_id: UUID
    original_trial_id: UUID
    seed_corpus_fingerprint: NonEmptyStr
    settings: DiagnosisSettings
    deterministic_model_key: NonEmptyStr | None
    candidate_ids: tuple[UUID, ...]
    unexplored_ids: tuple[UUID, ...]
    decisions: tuple[AllocationDecision, ...]
    ranked_interventions: tuple[InterventionEvidence, ...]
    ranked_episodes: tuple[EpisodeEvidence, ...]
    replays: tuple[ReplayExecution, ...]
    stopping_reason: Literal[
        "no_candidates", "budget_exhausted", "allocation_complete", "inconclusive"
    ]
    exploratory: Literal[True] = True
    findings: RemovalFindings | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


def _averages(metrics: list[ReplayMetrics]) -> ArmAverages:
    return ArmAverages(
        success_rate=fmean(metric.success for metric in metrics),
        operational_failure_rate=fmean(
            metric.operational_failure for metric in metrics
        ),
        semantic_failure_rate=fmean(metric.semantic_failure for metric in metrics),
        mean_tool_calls=fmean(metric.tool_calls for metric in metrics),
        mean_tool_failures=fmean(metric.tool_failures for metric in metrics),
        mean_latency_seconds=fmean(metric.latency_seconds for metric in metrics),
    )


def estimate_effects(
    pairs: tuple[ReplayPair, ...],
    replays: dict[UUID, ReplayExecution],
    settings: DiagnosisSettings,
) -> Effects:
    controls = [replays[pair.control.replay_id].metrics for pair in pairs]
    treatments = [replays[pair.intervention.replay_id].metrics for pair in pairs]
    control, intervention = _averages(controls), _averages(treatments)
    success = intervention.success_rate - control.success_rate
    operational = (
        control.operational_failure_rate - intervention.operational_failure_rate
    )
    semantic = control.semantic_failure_rate - intervention.semantic_failure_rate
    efficiency = fmean(
        (a.tool_calls - b.tool_calls) / max(a.tool_calls, b.tool_calls, 1)
        for a, b in zip(controls, treatments, strict=True)
    )
    w = settings.weights
    independent = {}
    for pair, before, after in zip(pairs, controls, treatments, strict=True):
        runs = (replays[pair.control.replay_id], replays[pair.intervention.replay_id])
        if (
            pair.independent_unit is not None
            and not (pair.control.cache_hit or pair.intervention.cache_hit)
            and not any(
                run.trace.model_settings.get("provider") == "scripted" for run in runs
            )
        ):
            independent.setdefault(
                pair.independent_unit, int(after.success) - int(before.success)
            )
    interval = None
    if len(independent) >= settings.min_independent_pairs:
        mean = fmean(independent.values())
        margin = sqrt(2 * -log(settings.alpha / 2) / len(independent))
        interval = (max(-1.0, mean - margin), min(1.0, mean + margin))
    return Effects(
        control=control,
        intervention=intervention,
        success_gain=success,
        operational_failure_reduction=operational,
        semantic_failure_reduction=semantic,
        normalized_tool_call_reduction=efficiency,
        latency_seconds_reduction=control.mean_latency_seconds
        - intervention.mean_latency_seconds,
        composite_score=(
            success * w.success
            + operational * w.operational
            + semantic * w.semantic
            + efficiency * w.efficiency
        )
        / (w.success + w.operational + w.semantic + w.efficiency),
        independent_pairs=len(independent),
        success_gain_interval=interval,
    )
