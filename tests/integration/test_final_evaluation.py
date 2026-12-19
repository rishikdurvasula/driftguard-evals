"""Protocol v1 verification using a generated synthetic bundle only."""

import json
import runpy
from hashlib import sha256
from pathlib import Path

import pytest

from driftguard_evals.cli import main
from driftguard_evals.final_eval import runtime
from driftguard_evals.final_eval.inputs import PROTOCOL, code_digest
from driftguard_evals.final_eval.run import ARMS

ROOT = Path(__file__).resolve().parents[2]
build = runpy.run_path(str(ROOT / "examples" / "final_evaluation_dry_run.py"))["build"]


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "synthetic"
    return root, build(root)


def invoke(bundle, output, *options):
    root, digest = bundle
    return main(
        [
            "final-evaluation",
            str(root),
            "--seal-sha256",
            digest,
            "--output",
            str(output),
            "--scripted",
            *options,
        ]
    )


def read(path):
    return json.loads(path.read_bytes())


def test_frozen_protocol_and_cli_code_identity(capsys):
    assert (
        sha256((ROOT / "docs/final_evaluation_protocol.md").read_bytes()).hexdigest()
        == PROTOCOL
    )
    assert main(["final-evaluation-code-hash"]) == 0
    assert capsys.readouterr().out.strip() == code_digest()


def test_complete_scripted_workflow_and_reproduction(bundle, tmp_path, monkeypatch):
    def no_provider(*args, **kwargs):
        pytest.fail("Synthetic CLI attempted a live HTTP request.")

    monkeypatch.setattr(runtime, "urlopen", no_provider)
    first, second = tmp_path / "first", tmp_path / "second"
    assert invoke(bundle, first) == invoke(bundle, second) == 0
    score = read(first / "scorecard.json")
    again = read(second / "scorecard.json")
    for key in ("coverage", "behavior", "diagnosis"):
        assert score[key] == again[key]
    assert score["independent_units"] == 0
    assert score["coverage"]["counts"] == {"complete": 20}
    assert score["detection"]["counts"] == {"fn": 0, "tp": 4, "fp": 1, "tn": 1}
    assert score["diagnosis"]["multiple_top1"]["n"] == 2
    assert score["diagnosis"]["groups"]["p-recover"]["replay"]["denominator"] == 4
    assert score["diagnosis"]["selective_recovery"]["denominator"] == 2
    assert score["diagnosis"]["groups"]["i-mismatch"]["replay"]["n"] == 0
    assert score["diagnosis"]["groups"]["i-mismatch"]["eligible"] is False
    assert score["diagnosis"]["unsupported_challenges"]["false_positive"]["n"] == 0
    assert score["repair"]["counts"] == {"accepted": 1, "deferred": 1, "rejected": 2}
    assert score["repair"]["preservation"]["n"] == 1
    assert score["repair"]["preservation"]["denominator"] == 2
    assert score["repair"]["rollback"]["n"] == 1
    assert score["repair"]["groups"]["inventory-accepted"]["rollback"]["scope_checked"]
    assert score["repair"]["original_recovery"]["denominator"] == 4
    assert score["repair"]["related_recovery"]["fraction"] is None
    assert score["cost"]["total"]["attempts"] == 265
    assert score["cost"]["total"]["prompt_counts_missing"] == 265

    assert read(first / "behavior/i-control/order-42.json") == ["anchor", *ARMS]
    assert read(first / "behavior/i-control/order-43.json") == [
        "anchor",
        *ARMS[1:],
        ARMS[0],
    ]
    assert (first / "repair/inventory-accepted/screen-digest.json").is_file()
    assert not (first / "repair/payment-rejected/screen-digest.json").exists()
    manifest = read(first / "unscored-seal.json")
    assert {
        name: sha256((first / name).read_bytes()).hexdigest() for name in manifest
    } == manifest
    traces = {
        arm: read(first / f"traces/behavior-i-multi-42-{arm}.json") for arm in ARMS
    }
    assert (
        len({trace["initial_snapshot"]["fingerprint"] for trace in traces.values()})
        == 1
    )
    for arm, trace in traces.items():
        assert (trace["trust"] is not None) == (arm == "contract_rules")
        first_messages = [
            m["content"] for m in trace["messages"] if m["role"] in {"user", "system"}
        ]
        assert "expected_state" not in "".join(first_messages)
        assert ("Required arguments:" in "".join(first_messages)) == (arm == "lookup")


def test_budget_exclusion_has_undefined_paired_denominators(bundle, tmp_path):
    output = tmp_path / "excluded"
    assert invoke(bundle, output, "--scripted-budget", "41") == 0
    score = read(output / "scorecard.json")
    assert score["cost"]["total"]["attempts"] == 0
    assert score["behavior"]["recency"]["complete_block_success"]["fraction"] is None
    assert score["detection"]["recall"]["denominator"] == 0
    assert score["repair"]["unattempted"] == 4
    assert score["coverage"]["counts"] == {"budget_excluded": 16, "ineligible": 4}


@pytest.mark.parametrize(
    "name", ["catalog.json", "candidates.json", "grades.json", "seal.json"]
)
def test_tampering_fails_before_output(bundle, tmp_path, capsys, name):
    root, _ = bundle
    path = root / name
    path.write_bytes(path.read_bytes() + b" ")
    output = tmp_path / "output"
    assert invoke(bundle, output) == 1
    assert "hash mismatch" in capsys.readouterr().err
    assert not output.exists()


def test_bad_mode_and_missing_seal(bundle, tmp_path, capsys):
    root, digest = bundle
    output = tmp_path / "output"
    assert (
        main(
            [
                "final-evaluation",
                str(root),
                "--seal-sha256",
                digest,
                "--output",
                str(output),
                "--authorize-live",
            ]
        )
        == 1
    )
    assert "mode does not match" in capsys.readouterr().err
    (root / "seal.json").unlink()
    assert invoke(bundle, output) == 1
    assert "seal.json" in capsys.readouterr().err
    assert not output.exists()


def test_holdout_is_opened_only_after_screen_and_wrong_hash_aborts(
    bundle, tmp_path, capsys
):
    root, _ = bundle
    # Rejected screening must never need this file.
    (root / "payment-rejected-hold.json").unlink()
    holdout = root / "inventory-accepted-hold.json"
    holdout.write_bytes(holdout.read_bytes() + b" ")
    output = tmp_path / "output"
    assert invoke(bundle, output) == 1
    assert "Sealed input hash mismatch" in capsys.readouterr().err
    assert (output / "repair/inventory-accepted/screen-digest.json").is_file()
    assert not (output / "scorecard.json").exists()


def test_connected_component_boundary_rejects_resealed_overlap(
    bundle, tmp_path, capsys
):
    root, _ = bundle
    catalog_path = root / "catalog.json"
    catalog = read(catalog_path)
    catalog["excluded_links"] = catalog["behavior"][0]["links"]
    catalog_path.write_text(json.dumps(catalog))
    seal_path = root / "seal.json"
    seal = read(seal_path)
    seal["catalog"]["sha256"] = sha256(catalog_path.read_bytes()).hexdigest()
    seal_path.write_text(json.dumps(seal))
    resealed = root, sha256(seal_path.read_bytes()).hexdigest()
    assert invoke(resealed, tmp_path / "output") == 1
    assert "overlap by lineage" in capsys.readouterr().err


def test_launch_accounting_keeps_failed_attempt_and_closes_window(tmp_path):
    from driftguard_evals.final_eval.scoring import chat_cost
    from driftguard_evals.runtime.model import ModelError

    class Failure:
        def settings(self):
            return {"seed": 42}

        def complete(self, messages, tools):
            raise ModelError("model_connection_error", "Synthetic timeout.")

    log = tmp_path / "server.log"
    log.write_text("context shift before evaluation\n")
    budget = runtime.Budget(tmp_path, max_attempts=6, server_log=log)
    assert budget.reserve(1)
    with log.open("a") as out:
        out.write("context shift during evaluation\n")
    with pytest.raises(ModelError, match="timeout"):
        budget.model("arm", 42, Failure()).complete((), ())
    budget.deadline = budget.started
    with pytest.raises(ModelError, match="budget exhausted"):
        budget.model("arm", 42, Failure()).complete((), ())
    assert not budget.reserve(1)
    assert budget.interrupted
    cost = chat_cost(budget.events)
    assert cost["attempts"] == cost["errors"] == cost["context_shift_reports"] == 1
    assert cost["prompt_tokens"] is None
    budget.archive_server_log()
    assert "before evaluation" not in (tmp_path / "ollama.log").read_text()


def test_provider_identity_is_checked_over_loopback_only(monkeypatch):
    from io import BytesIO

    responses = {
        "version": {"version": "0.40.22"},
        "tags": {
            "models": [
                {"name": "qwen3:4b", "digest": runtime.MODEL},
                {"name": "embeddinggemma:latest", "digest": runtime.EMBEDDER},
            ]
        },
    }

    def local(url, timeout):
        assert url.startswith("http://127.0.0.1:11434/api/")
        return BytesIO(json.dumps(responses[url.rsplit("/", 1)[1]]).encode())

    monkeypatch.setattr(runtime, "urlopen", local)
    assert runtime.verify_provider()["models"]["qwen3:4b"] == runtime.MODEL
    assert runtime.settings(43).model_dump() == {
        "seed": 43,
        "temperature": 0,
        "think": False,
        "timeout_seconds": 360,
        "num_ctx": 4096,
        "num_predict": 4096,
        "model": "qwen3:4b",
        "base_url": "http://127.0.0.1:11434",
    }
    responses["tags"]["models"][0]["digest"] = "0" * 64
    with pytest.raises(ValueError, match="digests"):
        runtime.verify_provider()
