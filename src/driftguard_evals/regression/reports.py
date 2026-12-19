"""Typed experiment records and descriptive and paired statistical comparisons."""

from collections.abc import Iterable
from math import comb, isclose, log, sqrt
from statistics import fmean
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from driftguard_evals.memory.retrieval import RetrievalSettings
from driftguard_evals.runtime.agent import ExecutionTrace, RunLimits, TerminationReason
from driftguard_evals.runtime.model import ToolMessage
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    SchemaVersion,
)

Arm = Literal["baseline", "drifted"]
Severity = Literal["none", "warning", "critical"]
Metric = Literal[
    "task_success_rate",
    "tool_failure_rate",
    "semantic_failure_rate",
    "runtime_failure_rate",
    "mean_latency_seconds",
    "mean_tool_calls",
]
PositiveFinite = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class SeverityThreshold(DriftGuardModel):
    warning: PositiveFinite
    critical: PositiveFinite

    @model_validator(mode="after")
    def check_order(self) -> "SeverityThreshold":
        if self.warning >= self.critical:
            raise ValueError("Warning threshold must be lower than critical.")
        return self


def _default_thresholds() -> dict[Metric, SeverityThreshold]:
    return {
        "task_success_rate": SeverityThreshold(warning=0.10, critical=0.25),
        "tool_failure_rate": SeverityThreshold(warning=0.10, critical=0.25),
        "semantic_failure_rate": SeverityThreshold(warning=0.10, critical=0.25),
        "runtime_failure_rate": SeverityThreshold(warning=0.10, critical=0.25),
        "mean_latency_seconds": SeverityThreshold(warning=0.25, critical=1.0),
        "mean_tool_calls": SeverityThreshold(warning=1, critical=3),
    }


class DetectionSettings(DriftGuardModel):
    thresholds: dict[Metric, SeverityThreshold] = Field(
        default_factory=_default_thresholds
    )
    min_independent_pairs: SchemaVersion = 8
    alpha: Annotated[float, Field(gt=0, lt=1)] = 0.05


class ExperimentSettings(DriftGuardModel):
    repetitions: SchemaVersion = 1
    max_workers: SchemaVersion = 1
    seed: Annotated[int, Field(strict=True, ge=0)] = 42
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    limits: RunLimits = Field(default_factory=RunLimits)
    detection: DetectionSettings = Field(default_factory=DetectionSettings)


class TrialSummary(DriftGuardModel):
    experiment_id: UUID
    trial_id: UUID
    task_id: NonEmptyStr
    repetition: SchemaVersion
    seed: int
    arm: Arm
    model_settings: Payload
    initial_fingerprint: NonEmptyStr
    trace_path: NonEmptyStr
    retrieved_memory_ids: tuple[UUID, ...]
    success: bool
    tool_calls: int
    tool_failures: int
    semantic_failure: bool
    termination_reason: TerminationReason
    latency_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class MatchedPair(DriftGuardModel):
    baseline: TrialSummary
    drifted: TrialSummary
    independent_unit: NonEmptyStr | None = None


class TrialArtifact(DriftGuardModel):
    trial: TrialSummary
    trace: ExecutionTrace


class ArmMetrics(DriftGuardModel):
    trials: int
    tool_calls: int
    tool_failures: int
    task_success_rate: float
    tool_failure_rate: float | None
    semantic_failure_rate: float
    runtime_failure_rate: float
    mean_latency_seconds: float
    mean_tool_calls: float


class MetricComparison(DriftGuardModel):
    metric: Metric
    unfavorable_delta: float | None
    severity: Severity


class PairedEvidence(DriftGuardModel):
    status: Literal["insufficient_evidence", "not_significant", "supports_regression"]
    independent_pairs: int
    baseline_only_successes: int
    drifted_only_successes: int
    p_value: float | None = None
    alpha: float
    practical_margin: float | None = None
    upper_success_loss_bound: float | None = None
    supports_no_practical_regression: bool | None = None


class RegressionComparison(DriftGuardModel):
    task_id: NonEmptyStr | None = None
    baseline: ArmMetrics
    drifted: ArmMetrics
    metrics: tuple[MetricComparison, ...]
    severity: Severity
    evidence: PairedEvidence


class ExperimentReport(DriftGuardModel):
    report_version: Literal[1] = 1
    experiment_id: UUID
    settings: ExperimentSettings
    seed_corpus_fingerprint: NonEmptyStr
    pairs: tuple[MatchedPair, ...]
    aggregate: RegressionComparison
    tasks: tuple[RegressionComparison, ...]
    severity: Severity


def summarize_trial(
    trace: ExecutionTrace,
    *,
    experiment_id: UUID,
    trial_id: UUID,
    repetition: int,
    seed: int,
    arm: Arm,
    latency_seconds: float,
) -> TrialSummary:
    results = [
        message.result for message in trace.messages if isinstance(message, ToolMessage)
    ]
    failures = sum(not result.success for result in results)
    return TrialSummary(
        experiment_id=experiment_id,
        trial_id=trial_id,
        task_id=trace.task.task_id,
        repetition=repetition,
        seed=seed,
        arm=arm,
        model_settings=trace.model_settings,
        initial_fingerprint=trace.initial_snapshot.fingerprint,
        trace_path=f"{experiment_id}/{trial_id}.json",
        retrieved_memory_ids=tuple(
            episode.memory_id for episode in trace.memory_context.episodes
        )
        if trace.memory_context
        else (),
        success=trace.outcome.success,
        tool_calls=len(results),
        tool_failures=failures,
        semantic_failure=(
            trace.termination_reason == "completed"
            and not trace.outcome.success
            and bool(results)
            and failures == 0
        ),
        termination_reason=trace.termination_reason,
        latency_seconds=latency_seconds,
    )


def _metrics(trials: tuple[TrialSummary, ...]) -> ArmMetrics:
    calls = sum(trial.tool_calls for trial in trials)
    failures = sum(trial.tool_failures for trial in trials)
    return ArmMetrics(
        trials=len(trials),
        tool_calls=calls,
        tool_failures=failures,
        task_success_rate=fmean(trial.success for trial in trials),
        tool_failure_rate=failures / calls if calls else None,
        semantic_failure_rate=fmean(trial.semantic_failure for trial in trials),
        runtime_failure_rate=fmean(
            trial.termination_reason != "completed" for trial in trials
        ),
        mean_latency_seconds=fmean(trial.latency_seconds for trial in trials),
        mean_tool_calls=calls / len(trials),
    )


def paired_success_evidence(
    pairs: Iterable[MatchedPair],
    *,
    minimum: int,
    alpha: float,
    practical_margin: float | None = None,
) -> PairedEvidence:
    """One-sided exact McNemar test over declared independent, eligible pairs."""
    units = {}
    for pair in pairs:
        unit = pair.independent_unit
        if unit is None:
            continue
        if any(
            trial.model_settings.get("provider") == "scripted"
            for trial in (pair.baseline, pair.drifted)
        ):
            continue
        if unit in units:
            raise ValueError(f"Duplicate independent unit: {unit}")
        units[unit] = pair
    losses = sum(
        pair.baseline.success and not pair.drifted.success for pair in units.values()
    )
    gains = sum(
        pair.drifted.success and not pair.baseline.success for pair in units.values()
    )
    p_value = None
    upper_bound = None
    status = "insufficient_evidence"
    if len(units) >= minimum:
        discordant = losses + gains
        p_value = (
            sum(comb(discordant, count) for count in range(losses, discordant + 1))
            / 2**discordant
        )
        status = "supports_regression" if p_value <= alpha else "not_significant"
        if practical_margin is not None:
            # Each paired success loss lies in [-1, 1]. Hoeffding bounds its mean.
            count = len(units)
            upper_bound = min(
                1.0, (losses - gains) / count + sqrt(2 * -log(alpha) / count)
            )
    return PairedEvidence(
        status=status,
        independent_pairs=len(units),
        baseline_only_successes=losses,
        drifted_only_successes=gains,
        p_value=p_value,
        alpha=alpha,
        practical_margin=practical_margin,
        upper_success_loss_bound=upper_bound,
        supports_no_practical_regression=(
            upper_bound < practical_margin
            if upper_bound is not None and practical_margin is not None
            else None
        ),
    )


def highest_severity(values: Iterable[Severity]) -> Severity:
    ranks: tuple[Severity, ...] = ("none", "warning", "critical")
    return max(values, key=ranks.index, default="none")


def compare(
    pairs: tuple[MatchedPair, ...],
    settings: DetectionSettings,
    *,
    alpha: float,
    task_id: str | None = None,
) -> RegressionComparison:
    baseline = _metrics(tuple(pair.baseline for pair in pairs))
    drifted = _metrics(tuple(pair.drifted for pair in pairs))
    comparisons = []
    for metric, threshold in settings.thresholds.items():
        before, after = getattr(baseline, metric), getattr(drifted, metric)
        delta = None if before is None or after is None else after - before
        if delta is not None and metric == "task_success_rate":
            delta = -delta
        severity = "none"
        if delta is not None:
            if delta >= threshold.critical or isclose(delta, threshold.critical):
                severity = "critical"
            elif delta >= threshold.warning or isclose(delta, threshold.warning):
                severity = "warning"
        comparisons.append(
            MetricComparison(metric=metric, unfavorable_delta=delta, severity=severity)
        )
    task_threshold = settings.thresholds.get("task_success_rate")
    return RegressionComparison(
        task_id=task_id,
        baseline=baseline,
        drifted=drifted,
        metrics=tuple(comparisons),
        severity=highest_severity(metric.severity for metric in comparisons),
        evidence=paired_success_evidence(
            pairs,
            minimum=settings.min_independent_pairs,
            alpha=alpha,
            practical_margin=task_threshold.warning
            if task_threshold is not None
            else None,
        ),
    )
