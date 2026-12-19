"""Frozen repair assurance with the preservation input opened after screening."""

from pathlib import Path
from uuid import uuid4

from driftguard_evals.diagnosis.evidence import ReplayMetrics
from driftguard_evals.regression.reports import TrialArtifact
from driftguard_evals.repair.overlay import OverlayJournal
from driftguard_evals.repair.records import (
    RepairReport,
    RepairSettings,
    SelectionDecision,
)
from driftguard_evals.repair.validation import (
    RepairValidator,
    safety_failures,
    summarize,
)
from driftguard_evals.tracing.snapshots import state_fingerprint

from .inputs import Preservation, signature


def assess_repair(
    family,
    bundle,
    validator: RepairValidator,
    related,
    source: TrialArtifact,
    publish,
    diagnosis_id,
    *,
    interrupted,
):
    config = RepairSettings(max_candidates=2, max_screen_rounds=1, max_replays=10)
    validations = []
    decisions = []
    survivors = []
    for index, candidate in enumerate(family.candidates):
        if interrupted():
            break
        measured = (
            (
                source.trace,
                ReplayMetrics.from_trace(source.trace, source.trial.latency_seconds),
            )
            if index == 0
            else None
        )
        original = validator.original_pair(candidate, 42, measured_control=measured)
        screen = validator.scenario_pair(candidate, related, 42, held_out=False)
        validations.extend((original, screen))
        decisions.append(
            SelectionDecision(
                candidate_id=candidate.candidate_id,
                action="pilot",
                reason="One original and related pair.",
            )
        )
        before, nearby = summarize([original]), summarize([screen])
        gain = before.repaired_successes - before.control_successes
        failures = (*safety_failures(before, config), *safety_failures(nearby, config))
        if failures or gain < config.min_recovery_gain:
            decisions.append(
                SelectionDecision(
                    candidate_id=candidate.candidate_id,
                    action="eliminate",
                    reason=" ".join(failures) or "Original recovery gate failed.",
                )
            )
            continue
        survivors.append(
            (
                candidate,
                before,
                nearby,
                (
                    gain,
                    nearby.repaired_successes - nearby.control_successes,
                    -nearby.operational_failure_increase,
                    -nearby.mean_added_tool_calls,
                    -len(candidate.edits),
                ),
            )
        )

    selected = before = nearby = held = None
    decision = "deferred"
    reasons = ("No frozen candidate or no original control reproduced a failure.",)
    if survivors and not interrupted():
        selected, before, nearby, _ = max(survivors, key=lambda entry: entry[-1])
        decisions.append(
            SelectionDecision(
                candidate_id=selected.candidate_id,
                action="select",
                reason="Selected using original and related results only.",
            )
        )
        publish(
            "screen-seal",
            {
                "candidate": selected.model_dump(mode="json"),
                "settings": config.model_dump(mode="json"),
                "source": source.model_dump(mode="json"),
                "receipts": [p.model_dump(mode="json") for p in validations],
                "preservation": family.preservation.model_dump(mode="json"),
            },
        )
        preservation = Preservation.model_validate_json(
            family.preservation.read(bundle)
        )
        if (
            preservation.case.scenario_id != family.preservation_case_id
            or signature(preservation.case) != family.preservation_signature
            or preservation.case.environment != family.source.environment
        ):
            raise ValueError("Preservation input differs from the sealed reservation.")
        scenario = preservation.case.bind(preservation.grade)
        pair = validator.scenario_pair(selected, scenario, 43, held_out=True)
        validations.append(pair)
        held = summarize([pair])
        failures = safety_failures(held, config)
        if failures:
            decision, reasons = "rejected", failures
        elif (
            held.context_exposures < config.min_held_out_exposures
            or held.exposed_control_successes < config.min_held_out_control_successes
        ):
            reasons = ("Insufficient exposed and successful preservation controls.",)
        else:
            decision, reasons = (
                "accepted",
                (
                    "Original recovery, related safety and independent preservation passed.",
                ),
            )
        decisions.append(
            SelectionDecision(
                candidate_id=selected.candidate_id,
                action="held_out",
                reason=" ".join(reasons),
            )
        )
    elif any(
        p.stage == "original" and not p.control_metrics.success for p in validations
    ):
        decision, reasons = "rejected", ("No frozen candidate passed screening.",)

    report = RepairReport(
        repair_id=uuid4(),
        diagnosis_id=diagnosis_id,
        original_trial_id=source.trial.trial_id,
        experiment_id=source.trial.experiment_id,
        seed_corpus_fingerprint=validator.original.seed_corpus_fingerprint,
        settings=config,
        candidates=family.candidates,
        rejected_hypotheses=(),
        selection=tuple(decisions),
        validation=tuple(validations),
        selected_candidate_id=selected.candidate_id if selected else None,
        related_task_ids=(related.scenario_id,),
        held_out_task_ids=(family.preservation_case_id,),
        original_summary=before,
        related_summary=nearby,
        held_out_summary=held,
        decision=decision,
        reasons=reasons,
    )
    publish("repair", report.model_dump(mode="json"))
    return report


def check_rollback(
    report: RepairReport, validator: RepairValidator, folder: Path
) -> dict:
    journal = OverlayJournal(folder / "rollback.sqlite")
    pair = next(p for p in report.validation if p.stage == "held_out")
    version = pair.control.initial_snapshot.behavior_version
    context = pair.control.memory_context
    before = state_fingerprint(
        [e.model_dump(mode="json") for e in validator.corpus.list()]
    )
    activation = journal.activate(report)
    presented = journal.apply(context, version)
    unrelated = journal.apply(context, version + "-different")
    universal = {
        edit.original.memory_id: edit
        for edit in activation.candidate.edits
        if edit.behavior_version is None
    }
    expected = tuple(
        universal[e.memory_id].replacement
        if e.memory_id in universal and universal[e.memory_id].original == e
        else e
        for e in context.episodes
    )
    scope_matches = unrelated.episodes == tuple(e for e in expected if e is not None)
    restored = (
        journal.rollback() is None
        and journal.current() is None
        and journal.apply(context, version) == context
    )
    return {
        "passes": presented != context
        and presented == pair.repaired.memory_context
        and restored
        and scope_matches
        and state_fingerprint(
            [e.model_dump(mode="json") for e in validator.corpus.list()]
        )
        == before,
        "restored": restored,
        "scope_checked": scope_matches,
        "corpus_before": before,
    }
