"""Run the scripted release walkthrough, or an explicitly approved live manifest."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.diagnosis.replay import EnvironmentReplay
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.repair.records import RepairReport
from driftguard_evals.sdk import (
    ExperimentArchive,
    OverlayJournal,
    activate_repair,
    builtin_registry,
    load_manifest,
    rollback_repair,
    run_workflow,
)

DEFAULT_MANIFEST = Path(__file__).resolve().parent / "experiments" / "demo.json"


def walkthrough(manifest_path: Path, root: Path, *, live: bool = False) -> dict:
    manifest = load_manifest(manifest_path)
    config = manifest.config
    scripted = (
        config.model.name == "scripted"
        and (
            config.hypothesis_model is None
            or config.hypothesis_model.name == "scripted"
        )
        and (config.embedder is None or config.embedder.name == "token_fixture")
    )
    if not scripted and not live:
        raise ValueError("Live adapters require explicit approval and the --live flag.")
    registry = builtin_registry()
    summary = run_workflow(
        manifest, root, registry, input_directory=manifest_path.parent
    )
    archive = ExperimentArchive(root / summary.run_id / "archive")
    report = archive.recover(summary.experiment_id)
    if report is None:
        raise ValueError("The walkthrough experiment archive is missing.")
    changes = [
        pair
        for pair in report.pairs
        if pair.baseline.success and not pair.drifted.success
    ]
    record = {
        "demonstration": "scripted engineering verification"
        if scripted
        else "live local execution",
        "summary": summary.model_dump(mode="json"),
        "regression": None,
        "diagnosis": None,
        "repair": None,
        "overlay": {"status": "inconclusive"},
    }
    if not changes:
        record["overlay"]["reason"] = (
            "No matched success-to-failure regression was observed."
        )
        return record

    steps = WorkflowRegistry(root)
    diagnosis_steps = [
        name
        for name in steps.completed_steps(summary.run_id)
        if name.startswith("diagnosis-")
    ]
    diagnosis = None
    if diagnosis_steps:
        diagnosis = DiagnosisReport.model_validate_json(
            steps.read_step(summary.run_id, diagnosis_steps[0])[0]
        )
    pair = next(
        (
            pair
            for pair in changes
            if diagnosis and pair.drifted.trial_id == diagnosis.original_trial_id
        ),
        changes[0],
    )
    before = archive.load_trace(pair.baseline.trial_id)
    failed = archive.load_trace(pair.drifted.trial_id)
    if before is None or failed is None:
        raise ValueError("The walkthrough matched pair has missing traces.")
    original = failed.trace
    record["regression"] = {
        "task_id": original.task.task_id,
        "baseline_success": before.trace.outcome.success,
        "drifted_success": original.outcome.success,
        "baseline_state": before.trace.final_snapshot.state,
        "drifted_state": original.final_snapshot.state,
        "supplied_episodes": [
            episode.model_dump(mode="json")
            for episode in original.memory_context.episodes
        ]
        if original.memory_context is not None
        else [],
    }
    if diagnosis is None:
        record["overlay"]["reason"] = "There is no recorded diagnosis."
        return record
    record["diagnosis"] = {
        "diagnosis_id": str(diagnosis.diagnosis_id),
        "ranked_episodes": [
            item.model_dump(mode="json") for item in diagnosis.ranked_episodes
        ],
        "exploratory": diagnosis.exploratory,
    }
    saved = steps.read_step(summary.run_id, f"repair-{diagnosis.diagnosis_id}")
    if saved is None:
        record["overlay"]["reason"] = "There is no recorded repair validation."
        return record
    repair = RepairReport.model_validate_json(saved[0])
    record["repair"] = {
        "repair_id": str(repair.repair_id),
        "decision": repair.decision,
        "reasons": repair.reasons,
        "held_out": repair.held_out_summary.model_dump(mode="json")
        if repair.held_out_summary
        else None,
    }
    if repair.decision != "accepted":
        record["overlay"]["reason"] = "Held-out validation did not accept the repair."
        return record

    # Use a fresh journal per demonstration even when the experiment was resumed.
    from uuid import uuid4

    journal_path = root / summary.run_id / f"walkthrough-{uuid4()}.sqlite"
    journal = OverlayJournal(journal_path)
    context = original.memory_context
    behavior = original.initial_snapshot.behavior_version
    factory = registry.models[config.model.name]
    replay = EnvironmentReplay(
        original,
        report.seed_corpus_fingerprint,
        lambda settings, seed: factory(config.model.options, seed),
        None,
        {},
        registry.environments[original.initial_snapshot.environment_type],
    )
    seed = original.model_settings.get("seed", pair.drifted.seed)
    active = activate_repair(journal, repair)
    try:
        applied = journal.apply(context, behavior)
        _, execution, _ = replay.execute(applied, seed)
    finally:
        rollback_repair(journal)
    restored = journal.apply(context, behavior)
    record["overlay"] = {
        "status": "recovered_and_rolled_back"
        if execution.metrics.success
        else "replay_failed_and_rolled_back",
        "candidate_id": str(active.candidate.candidate_id),
        "replay_success": execution.metrics.success,
        "memory_context_changed": applied != context,
        "rollback_restored_context": restored == context and journal.current() is None,
        "journal": str(journal_path),
    }
    with TemporaryDirectory(dir=journal_path.parent) as temporary:
        staged = Path(temporary) / "result.json"
        staged.write_text(json.dumps(record, indent=2), encoding="utf-8")
        staged.replace(journal_path.with_suffix(".json"))
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--root", type=Path, default=Path("artifacts"))
    parser.add_argument(
        "--live",
        action="store_true",
        help="Enable an explicitly approved local live demonstration.",
    )
    args = parser.parse_args()
    result = walkthrough(args.manifest, args.root, live=args.live)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
