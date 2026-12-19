import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from driftguard_evals.cli import main
from driftguard_evals.experiments.config import ManifestScript, load_manifest
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.sdk import (
    assemble_dataset,
    builtin_registry,
    export_report,
    run_workflow,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "examples" / "experiments" / "demo.json"


def test_end_to_end_cross_domain_workflow_and_stage_exports(tmp_path, capsys):
    root = tmp_path / "results"
    assert main(["run", str(MANIFEST), "--root", str(root)]) == 0
    assert "scripted-demo" in capsys.readouterr().out
    result = export_report(root, "scripted-demo")
    assert result.pair_count == 10
    assert result.baseline_success == 1
    assert result.drifted_success == 0.8
    assert result.regression_precision == result.regression_recall == 1
    assert result.diagnosis_top1_accuracy == 1
    assert result.independent_pairs == 0
    assert result.baseline_model_calls == result.drifted_model_calls == 20
    assert result.repair_decisions == ("accepted",)
    assert result.repair_recovered_tasks == 1
    assert result.beneficial_episode_exclusions["diagnosis_only"] == 2
    assert result.beneficial_episode_exclusions["diagnosis_and_repair"] == 0
    assert "contention" in result.latency_note
    assert {
        "memoryless",
        "recency",
        "similarity",
        "diagnosis_only",
        "diagnosis_and_repair",
        "observational_utility",
        "counterfactual_rules",
        "version_aware",
    } <= result.baseline_policy_success.keys()
    archive = ExperimentArchive(root / "scripted-demo" / "archive")
    report = archive.recover(result.experiment_id)
    for pair in report.pairs:
        source = archive.load_trace(pair.drifted.trial_id).trace
        assert source.initial_snapshot.fingerprint == pair.baseline.initial_fingerprint
        assert "expected_state" not in source.messages[0].content
        assert "implicated_episode_ids" not in source.messages[0].content
    dataset = assemble_dataset(root, ["scripted-demo"])
    assert dataset.train
    assert not any(
        row.task_family == "inventory_repair_holdout" for row in dataset.train
    )
    assert (
        main(["report", "scripted-demo", "--root", str(root), "--format", "json"]) == 0
    )
    assert json.loads(capsys.readouterr().out)["experiment_id"] == str(
        result.experiment_id
    )
    exported = tmp_path / "dataset.json"
    assert (
        main(["dataset", str(MANIFEST), "--root", str(root), "--output", str(exported)])
        == 0
    )
    assert json.loads(exported.read_bytes())["dataset_version"] == 1
    assert (
        main(
            [
                "assemble",
                str(tmp_path / "merged.json"),
                "scripted-demo",
                "--root",
                str(root),
            ]
        )
        == 0
    )
    assert WorkflowRegistry(root).status("scripted-demo") == "completed"


def test_retry_reuses_completed_pairs_and_recovers_unindexed_publication(tmp_path):
    manifest = load_manifest(MANIFEST)
    manifest = manifest.model_copy(
        update={
            "config": manifest.config.model_copy(
                update={
                    "trials": manifest.config.trials.model_copy(
                        update={"max_workers": 1}
                    ),
                }
            )
        }
    )
    registry = builtin_registry()
    invocations = []

    def flaky(options, seed):
        invocations.append(seed)
        if len(invocations) == 3:
            raise RuntimeError("interrupted fixture")
        return ManifestScript(options, seed)

    registered = replace(registry, models={**registry.models, "scripted": flaky})
    with pytest.raises(RuntimeError, match="interrupted"):
        run_workflow(manifest, tmp_path, registered, until="regress")
    status = WorkflowRegistry(tmp_path)
    assert status.status("scripted-demo") == "failed"
    saved = tuple(
        step
        for step in status.completed_steps("scripted-demo")
        if step.startswith("pair-")
    )
    assert len(saved) == 1
    pair_before, checksum = status.read_step("scripted-demo", saved[0])

    result = run_workflow(manifest, tmp_path, registered, until="regress")
    assert (
        len(invocations) == 21
    )  # Two completed calls, one raised call, 18 fresh calls.
    assert status.read_step("scripted-demo", saved[0]) == (pair_before, checksum)
    assert status.status("scripted-demo") == "completed"
    archive_path = tmp_path / "scripted-demo" / "archive"
    with sqlite3.connect(archive_path / "index.sqlite") as db:
        db.execute("DELETE FROM trials")
        db.execute("DELETE FROM experiments")
    repeated = run_workflow(manifest, tmp_path, registered, until="regress")
    assert repeated == result and len(invocations) == 21
    archive = ExperimentArchive(archive_path)
    published = archive.get_report(result.experiment_id)
    first = published.pairs[0].baseline
    path = archive_path / first.trace_path
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="integrity"):
        run_workflow(manifest, tmp_path, registered, until="regress")


def test_cli_rejects_unknown_adapter_and_locked_tuning(tmp_path, capsys):
    source = load_manifest(MANIFEST)
    # Use absolute fixture paths to keep the copied declarative manifest portable within the test.
    config = source.config.model_dump(mode="json")
    for case in config["cases"]:
        case["path"] = str((MANIFEST.parent / case["path"]).resolve())
    config["model"]["name"] = "builtins:eval"
    invalid = tmp_path / "bad.json"
    invalid.write_text(json.dumps(config))
    assert main(["detect", str(invalid), "--root", str(tmp_path / "runs")]) == 1
    assert "not explicitly registered" in capsys.readouterr().err
    config["model"] = source.config.model.model_dump(mode="json")
    config["mode"] = "final"
    invalid.write_text(json.dumps(config))
    assert main(["evaluate", str(invalid), "--root", str(tmp_path / "runs")]) == 1
    assert "cannot generate or tune" in capsys.readouterr().err
    del config["diagnosis"], config["repair"]
    invalid.write_text(json.dumps(config))
    assert main(["evaluate", str(invalid), "--root", str(tmp_path / "runs")]) == 0


def test_external_sdk_example_runs_without_payment_specific_code():
    output = subprocess.check_output(
        [sys.executable, str(ROOT / "examples" / "external_integration.py")], text=True
    )
    assert json.loads(output)["actual_state"] == {"counter": 1}


def test_configured_trust_modes_preserve_comparator_boundary(tmp_path, monkeypatch):
    manifest = load_manifest(MANIFEST)
    raw = manifest.config.model_dump(mode="json")
    raw.pop("trust_mode")
    rules = type(manifest.config).model_validate(raw)
    assert rules.trust_mode == "rules"

    calls = []

    class Predictor:
        def predict(self, features):
            return None

    def load(path):
        calls.append(path)
        return Predictor()

    monkeypatch.setattr("driftguard_evals.experiments.workflow.load_predictor", load)
    checkpoint = tmp_path / "fixture-checkpoint"
    checkpoint.write_bytes(b"scripted fixture")
    for mode, policy in (
        ("rules", "contract_rules"),
        ("off", None),
        ("experimental", "hybrid_trust"),
    ):
        cfg = rules.model_copy(
            update={
                "run_id": f"trust-{mode}",
                "trust_mode": mode,
                "trust_checkpoint": str(checkpoint) if mode == "experimental" else None,
            }
        )
        result = run_workflow(
            manifest.model_copy(update={"config": cfg}),
            tmp_path,
            builtin_registry(),
            until="regress",
        )
        archive = ExperimentArchive(tmp_path / result.run_id / "archive")
        traces = [
            archive.load_trace(pair.drifted.trial_id).trace
            for pair in archive.recover(result.experiment_id).pairs
        ]
        assert all(
            (trace.trust.policy if trace.trust else None) == policy for trace in traces
        )
        if mode == "rules":
            assert any(
                decision.reason == "contract_contradiction"
                for trace in traces
                for decision in trace.trust.decisions
            )
        if mode == "off":
            assert any(
                "individual units" in trace.memory_context.rendered_context
                for trace in traces
                if trace.memory_context
            )
    assert calls == [checkpoint]
    with pytest.raises(ValueError, match="explicit trust_checkpoint"):
        type(rules).model_validate({**raw, "trust_mode": "experimental"})
