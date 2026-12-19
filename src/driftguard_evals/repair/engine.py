"""Select one repair without consulting holdout outcomes, then gate its acceptance."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

from driftguard_evals.adapters import (
    EnvironmentAdapter,
    ScenarioInput,
    resolve_adapter,
    scenario_case,
)
from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.diagnosis.replay import ReplayModelFactory
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.runner import EmbedderFactory
from driftguard_evals.repair.generation import generate_candidates
from driftguard_evals.repair.records import (
    RepairCandidate,
    RepairReport,
    RepairSettings,
    SelectionAction,
    SelectionDecision,
    TrainingEvidence,
    ValidationPair,
    ValidationSummary,
)
from driftguard_evals.repair.validation import (
    RepairValidator,
    safety_failures,
    summarize,
)
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.tracing.snapshots import canonical_json


def export_training_evidence(
    report: RepairReport, diagnosis: DiagnosisReport
) -> tuple[TrainingEvidence, ...]:
    if report.diagnosis_id != diagnosis.diagnosis_id:
        raise ValueError("Repair and diagnosis IDs differ.")
    common = {
        "repair_id": report.repair_id,
        "diagnosis_id": report.diagnosis_id,
        "experiment_id": report.experiment_id,
        "original_trial_id": report.original_trial_id,
    }
    runs = {run.replay_id: run for run in diagnosis.replays}
    rows = []
    for item in diagnosis.ranked_interventions:
        for pair in item.pairs:
            control, treated = (
                runs[pair.control.replay_id],
                runs[pair.intervention.replay_id],
            )
            rows.append(
                TrainingEvidence(
                    **common,
                    task_id=control.trace.task.task_id,
                    behavior_version=control.trace.initial_snapshot.behavior_version,
                    stage="diagnosis",
                    partition="exploratory",
                    action=item.intervention.kind,
                    episode_ids=item.intervention.episode_ids,
                    control_trace_id=control.trace.initial_snapshot.snapshot_id,
                    intervention_trace_id=treated.trace.initial_snapshot.snapshot_id,
                    control=control.metrics,
                    intervention=treated.metrics,
                    independent_unit=pair.independent_unit,
                    cache_hit=pair.control.cache_hit or pair.intervention.cache_hit,
                    context_changed=control.trace.messages[0]
                    != treated.trace.messages[0],
                    control_reproduced_original=pair.control_reproduced_original,
                )
            )
    candidates = {candidate.candidate_id: candidate for candidate in report.candidates}
    for pair in report.validation:
        candidate = candidates[pair.candidate_id]
        rows.append(
            TrainingEvidence(
                **common,
                task_id=pair.task_id,
                behavior_version=pair.control.initial_snapshot.behavior_version,
                stage=pair.stage,
                partition="evaluation_only"
                if pair.stage == "held_out"
                else "exploratory",
                action="+".join(edit.action for edit in candidate.edits),
                episode_ids=tuple(edit.original.memory_id for edit in candidate.edits),
                candidate_id=pair.candidate_id,
                validation_pair_id=pair.pair_id,
                control_trace_id=pair.control.initial_snapshot.snapshot_id,
                intervention_trace_id=pair.repaired.initial_snapshot.snapshot_id,
                control=pair.control_metrics,
                intervention=pair.repaired_metrics,
                context_changed=pair.context_changed,
                repair_decision=report.decision if pair.stage == "held_out" else None,
            )
        )
    return tuple(rows)


def _save(report: RepairReport, diagnosis: DiagnosisReport, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temporary:
        staged = Path(temporary) / str(report.repair_id)
        staged.mkdir()
        (staged / "report.json").write_text(report.model_dump_json(), encoding="utf-8")
        rows = export_training_evidence(report, diagnosis)
        (staged / "evidence.jsonl").write_text(
            "".join(row.model_dump_json() + "\n" for row in rows),
            encoding="utf-8",
        )
        staged.rename(directory / str(report.repair_id))


def repair_memory(
    diagnosis: DiagnosisReport,
    archive: ExperimentArchive,
    model_factory: ReplayModelFactory,
    *,
    related: Sequence[ScenarioInput],
    held_out: Sequence[ScenarioInput],
    output_directory: Path,
    settings: RepairSettings | None = None,
    hypothesis_model: AgentModel | None = None,
    embedder_factory: EmbedderFactory | None = None,
    adapters: Mapping[str, EnvironmentAdapter] | None = None,
) -> RepairReport:
    """Screen repairs on visible tasks and spend the holdout only on the selected repair."""
    config = settings or RepairSettings()
    artifact = archive.load_trace(diagnosis.original_trial_id)
    experiment = archive.get_report(diagnosis.experiment_id)
    if (
        artifact is None
        or experiment is None
        or artifact.trace.outcome.success
        or not any(pair.drifted == artifact.trial for pair in experiment.pairs)
        or diagnosis.seed_corpus_fingerprint != experiment.seed_corpus_fingerprint
    ):
        raise ValueError("Diagnosis does not match an archived failed drifted trial.")
    original = artifact.trace
    related, held_out = (
        tuple(map(scenario_case, related)),
        tuple(map(scenario_case, held_out)),
    )
    task_ids = [
        original.task.task_id,
        *(scenario.scenario_id for scenario in (*related, *held_out)),
    ]
    signatures = [
        canonical_json(
            {
                "instruction": original.task.instruction,
                "environment": original.initial_snapshot.environment_type,
                "state": original.initial_snapshot.state,
            }
        ),
        *(
            canonical_json(
                {
                    "instruction": scenario.instruction,
                    "environment": scenario.environment,
                    "state": resolve_adapter(scenario.environment, adapters)
                    .environment(scenario.starting_state, scenario.drifted_profile)
                    .snapshot(),
                }
            )
            for scenario in (*related, *held_out)
        ),
    ]
    if (
        not related
        or not held_out
        or len(set(task_ids)) != len(task_ids)
        or len(set(signatures)) != len(signatures)
    ):
        raise ValueError(
            "Supply disjoint original, related, and held-out task IDs and inputs."
        )
    if (
        experiment.settings.retrieval.policy == "similarity"
        and embedder_factory is None
    ):
        raise ValueError("Similarity validation requires an embedder factory.")

    seed = original.model_settings.get("seed", artifact.trial.seed)
    if type(seed) is not int:
        raise ValueError("The archived model seed must be an integer.")
    seed_episodes = archive.load_seed_corpus(experiment.experiment_id)
    baseline_episodes = {episode.memory_id: episode for episode in seed_episodes}
    if original.memory_context and any(
        baseline_episodes.get(episode.memory_id) != episode
        for episode in original.memory_context.episodes
    ):
        raise ValueError("Original memory context differs from the frozen corpus.")

    environment = resolve_adapter(
        original.initial_snapshot.environment_type, adapters
    ).environment(original.initial_snapshot.state, original.behavior_profile or {})
    if (
        environment.behavior_version != original.initial_snapshot.behavior_version
        or tuple(environment.list_tools()) != original.tools
    ):
        raise ValueError("Archived tool contracts differ from the current simulator.")
    candidates, rejected, model_settings = generate_candidates(
        diagnosis, original, hypothesis_model
    )
    decisions = []
    validations: list[ValidationPair] = []
    selected = None
    original_summary = related_summary = held_summary = None
    decision = "deferred"
    reasons = ("No supported repair candidates.",)
    screening_limit = config.max_replays - 2 * len(held_out) * config.held_out_rounds
    round_cost = 2 * (1 + len(related))

    with TemporaryDirectory(prefix="driftguard-repair-") as temporary:
        corpus = MemoryStore(Path(temporary) / "frozen.sqlite")
        for episode in reversed(seed_episodes):
            corpus.add(episode)
        validator = RepairValidator(
            original,
            corpus,
            experiment.seed_corpus_fingerprint,
            experiment.settings.retrieval,
            model_factory,
            embedder_factory,
            adapters,
        )
        survivors: dict[
            UUID, tuple[RepairCandidate, ValidationSummary, ValidationSummary, float]
        ] = {}
        rounds: dict[UUID, int] = {}

        def record(
            candidate: RepairCandidate, action: SelectionAction, reason: str
        ) -> None:
            decisions.append(
                SelectionDecision(
                    candidate_id=candidate.candidate_id, action=action, reason=reason
                )
            )

        def screen(candidate: RepairCandidate) -> None:
            previous = rounds.get(candidate.candidate_id, 0)
            trial_seed = seed + previous
            pairs = [
                validator.original_pair(candidate, trial_seed),
                *(
                    validator.scenario_pair(
                        candidate, scenario, trial_seed, held_out=False
                    )
                    for scenario in related
                ),
            ]
            rounds[candidate.candidate_id] = previous + 1
            validations.extend(pairs)
            record(
                candidate,
                "extend" if previous else "pilot",
                "Matched original and related tasks.",
            )
            all_pairs = [
                pair
                for pair in validations
                if pair.candidate_id == candidate.candidate_id
            ]
            before = summarize([pair for pair in all_pairs if pair.stage == "original"])
            nearby = summarize([pair for pair in all_pairs if pair.stage == "related"])
            failures = (
                *safety_failures(before, config),
                *safety_failures(nearby, config),
            )
            gain = (before.repaired_successes - before.control_successes) / before.pairs
            if before.control_successes == before.pairs:
                failures += ("The original control did not reproduce a task failure.",)
            elif gain < config.min_recovery_gain:
                failures += ("Original-task recovery is below the configured minimum.",)
            if failures:
                survivors.pop(candidate.candidate_id, None)
                record(candidate, "eliminate", " ".join(dict.fromkeys(failures)))
            else:
                survivors[candidate.candidate_id] = (candidate, before, nearby, gain)

        def priority(
            entry: tuple[RepairCandidate, ValidationSummary, ValidationSummary, float],
        ):
            candidate, _, nearby, gain = entry
            return (
                gain,
                nearby.repaired_successes / nearby.pairs
                - nearby.control_successes / nearby.pairs,
                -nearby.operational_failure_increase,
                -nearby.mean_added_tool_calls,
                -len(candidate.edits),
            )

        for index, candidate in enumerate(candidates):
            if (
                index >= config.max_candidates
                or 2 * len(validations) + round_cost > screening_limit
            ):
                record(
                    candidate,
                    "budget_skip",
                    "Candidate cap or screening budget reached.",
                )
            else:
                screen(candidate)
        while survivors and 2 * len(validations) + round_cost <= screening_limit:
            leader = max(survivors.values(), key=priority)[0]
            if rounds[leader.candidate_id] >= config.max_screen_rounds:
                break
            screen(leader)

        if survivors:
            selected, original_summary, related_summary, _ = max(
                survivors.values(), key=priority
            )
            record(
                selected, "select", "Selected using original and related results only."
            )
            pairs = [
                validator.scenario_pair(
                    selected,
                    scenario,
                    seed + config.max_screen_rounds + index,
                    held_out=True,
                )
                for index in range(config.held_out_rounds)
                for scenario in held_out
            ]
            validations.extend(pairs)
            held_summary = summarize(pairs)
            reasons = safety_failures(held_summary, config)
            if reasons:
                decision = "rejected"
            elif (
                held_summary.context_exposures < config.min_held_out_exposures
                or held_summary.exposed_control_successes
                < config.min_held_out_control_successes
            ):
                reasons = (
                    "Held-out evidence has too few exposed contexts or successful controls.",
                )
            else:
                decision = "accepted"
                reasons = (
                    "Original recovery and all related and held-out gates passed.",
                )
            record(
                selected, "held_out", f"{decision.capitalize()}. " + " ".join(reasons)
            )
        elif validations:
            decision = "rejected"
            if not any(
                pair.stage == "original" and not pair.control_metrics.success
                for pair in validations
            ):
                decision = "deferred"
                reasons = ("No unchanged control reproduced an original-task failure.",)
            else:
                reasons = (
                    "No screened candidate passed the recovery and safety gates.",
                )
        elif candidates:
            reasons = (
                "Replay budget cannot cover a screening round and the locked holdout.",
            )

    report = RepairReport(
        repair_id=uuid4(),
        diagnosis_id=diagnosis.diagnosis_id,
        original_trial_id=diagnosis.original_trial_id,
        experiment_id=diagnosis.experiment_id,
        seed_corpus_fingerprint=diagnosis.seed_corpus_fingerprint,
        hypothesis_model_settings=model_settings,
        settings=config,
        candidates=candidates,
        rejected_hypotheses=rejected,
        selection=tuple(decisions),
        validation=tuple(validations),
        selected_candidate_id=selected.candidate_id if selected else None,
        related_task_ids=tuple(scenario.scenario_id for scenario in related),
        held_out_task_ids=tuple(scenario.scenario_id for scenario in held_out),
        original_summary=original_summary,
        related_summary=related_summary,
        held_out_summary=held_summary,
        decision=decision,
        reasons=reasons,
    )
    _save(report, diagnosis, output_directory)
    return report
