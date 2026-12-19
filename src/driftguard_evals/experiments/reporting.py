"""Metrics from recorded outputs and optional controlled evaluation truth."""

from uuid import UUID

from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.experiments.config import ResolvedCase
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import ExperimentReport
from driftguard_evals.repair.records import RepairReport
from driftguard_evals.runtime.model import AssistantMessage
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr
from driftguard_evals.trust.evaluation import PolicyEvaluation


class RunSummary(DriftGuardModel):
    run_id: NonEmptyStr
    mode: NonEmptyStr
    experiment_id: UUID
    baseline_success: float
    drifted_success: float
    pair_count: int
    independent_pairs: int
    severity: NonEmptyStr
    evidence_status: NonEmptyStr
    diagnosis_ids: tuple[UUID, ...]
    repair_ids: tuple[UUID, ...]
    repair_decisions: tuple[str, ...]
    repair_recovered_tasks: int
    repair_new_failures: int
    regression_precision: float | None
    regression_recall: float | None
    diagnosis_top1_accuracy: float | None
    baseline_model_calls: int
    drifted_model_calls: int
    intervention_model_calls: int
    mean_baseline_latency_seconds: float
    mean_drifted_latency_seconds: float
    latency_note: NonEmptyStr
    baseline_policy_success: dict[str, float]
    beneficial_episode_exclusions: dict[str, int]
    dataset_available: bool

    def text(self) -> str:
        return (
            f"# Experiment {self.run_id}\n\n"
            f"- Mode: {self.mode}\n"
            f"- Matched pairs: {self.pair_count}\n"
            f"- Task success: {self.baseline_success:.1%} baseline, {self.drifted_success:.1%} drifted\n"
            f"- Severity: {self.severity}\n"
            f"- Paired evidence: {self.evidence_status} ({self.independent_pairs} independent pairs)\n"
            f"- Repair decisions: {', '.join(self.repair_decisions) or 'none'}\n"
            f"- Timing: {self.latency_note}\n"
        )


def _calls(trace):
    if trace.model_calls is not None:
        return trace.model_calls
    return sum(isinstance(message, AssistantMessage) for message in trace.messages)


def summarize_run(
    run_id: str,
    mode: str,
    report: ExperimentReport,
    archive: ExperimentArchive,
    cases: tuple[ResolvedCase, ...],
    diagnoses: tuple[DiagnosisReport, ...],
    repairs: tuple[RepairReport, ...],
    policies: dict[str, PolicyEvaluation],
    *,
    dataset_available: bool,
) -> RunSummary:
    truth = {case.scenario.scenario_id: case.source for case in cases}
    predictions = [
        (
            any(
                metric.metric == "task_success_rate" and metric.severity != "none"
                for metric in comparison.metrics
            ),
            truth[comparison.task_id].expected_regression,
        )
        for comparison in report.tasks
        if truth[comparison.task_id].expected_regression is not None
    ]
    positives = sum(predicted and expected for predicted, expected in predictions)
    predicted_positive = sum(predicted for predicted, _ in predictions)
    actual_positive = sum(expected for _, expected in predictions)
    totals = {"baseline": 0, "drifted": 0}
    trial_tasks = {}
    for pair in report.pairs:
        for trial in (pair.baseline, pair.drifted):
            artifact = archive.load_trace(trial.trial_id)
            if artifact is None:
                raise ValueError(f"Missing indexed trace {trial.trial_id}.")
            totals[trial.arm] += _calls(artifact.trace)
            trial_tasks[trial.trial_id] = trial.task_id
    correct = []
    for diagnosis in diagnoses:
        implicated = truth[
            trial_tasks[diagnosis.original_trial_id]
        ].implicated_episode_ids
        if implicated:
            correct.append(
                bool(
                    diagnosis.ranked_episodes
                    and diagnosis.ranked_episodes[0].success_gain > 0
                    and diagnosis.ranked_episodes[0].episode_id in implicated
                )
            )
    excluded = {}
    reference = policies.get("recency")
    for name, policy in policies.items():
        if reference is not None and name not in {
            "memoryless",
            "recency",
            "similarity",
        }:
            excluded[name] = sum(
                len(
                    {
                        episode.memory_id for episode in before.memory_context.episodes
                    }.intersection(
                        truth[trace.task.task_id].beneficial_episode_ids
                    ).difference(
                        episode.memory_id for episode in trace.memory_context.episodes
                    )
                )
                for before, trace in zip(reference.traces, policy.traces, strict=True)
            )
    interventions = {
        run.trace.initial_snapshot.snapshot_id: run.trace
        for diagnosis in diagnoses
        for run in diagnosis.replays
    }
    interventions.update(
        {
            trace.initial_snapshot.snapshot_id: trace
            for repair in repairs
            for pair in repair.validation
            for trace in (pair.control, pair.repaired)
        }
    )
    return RunSummary(
        run_id=run_id,
        mode=mode,
        experiment_id=report.experiment_id,
        baseline_success=report.aggregate.baseline.task_success_rate,
        drifted_success=report.aggregate.drifted.task_success_rate,
        pair_count=len(report.pairs),
        independent_pairs=report.aggregate.evidence.independent_pairs,
        severity=report.severity,
        evidence_status=report.aggregate.evidence.status,
        diagnosis_ids=tuple(item.diagnosis_id for item in diagnoses),
        repair_ids=tuple(item.repair_id for item in repairs),
        repair_decisions=tuple(item.decision for item in repairs),
        repair_recovered_tasks=sum(
            item.original_summary.recovered_tasks
            for item in repairs
            if item.original_summary is not None
        ),
        repair_new_failures=sum(
            item.held_out_summary.newly_failed_tasks
            for item in repairs
            if item.held_out_summary is not None
        ),
        regression_precision=positives / predicted_positive
        if predicted_positive
        else None,
        regression_recall=positives / actual_positive if actual_positive else None,
        diagnosis_top1_accuracy=sum(correct) / len(correct) if correct else None,
        baseline_model_calls=totals["baseline"],
        drifted_model_calls=totals["drifted"],
        intervention_model_calls=sum(_calls(trace) for trace in interventions.values()),
        mean_baseline_latency_seconds=report.aggregate.baseline.mean_latency_seconds,
        mean_drifted_latency_seconds=report.aggregate.drifted.mean_latency_seconds,
        latency_note="Concurrent wall-clock latency includes local contention."
        if report.settings.max_workers > 1
        else "Sequential wall-clock latency.",
        baseline_policy_success={
            name: policy.task_success_rate for name, policy in policies.items()
        },
        beneficial_episode_exclusions=excluded,
        dataset_available=dataset_available,
    )
