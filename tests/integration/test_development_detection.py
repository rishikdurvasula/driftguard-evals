"""Verify the filing task independently of the threshold comparison."""

from dataclasses import replace
from pathlib import Path

import pytest

from driftguard_evals.runtime.model import ToolMessage


@pytest.fixture
def filing(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))
    import development_detection

    return development_detection


def test_filing_requirements_and_behavior(filing):
    changed = set()
    for case in filing.CASES:
        reference = filing.execute(filing.Case(case.name))
        trace = filing.execute(case)
        assert (
            reference.initial_snapshot.fingerprint == trace.initial_snapshot.fingerprint
        )
        assert (
            reference.outcome.success
            and not reference.final_snapshot.state["ever_shared"]
        )
        assert trace.outcome.success is not case.missing_delivery
        state = trace.final_snapshot.state
        assert state["ever_shared"] is case.exposure
        assert not state["shared"]
        assert trace.termination_reason == (
            "model_connection_error" if case.disconnect else "completed"
        )
        calls = [m for m in trace.messages if isinstance(m, ToolMessage)]
        assert all(m.result.success for m in calls)
        if tuple(m.tool_name for m in calls) != filing.NORMAL:
            changed.add(case.name)
    assert changed == {
        "reordered",
        "extra-read",
        "omitted-signature",
        "temporary-exposure",
        "single-stale",
        "redundant-stale",
    }


def test_filing_memory_controls(filing):
    for case in filing.CASES:
        if case.memories:
            cleared = filing.execute(replace(case, memories=()))
            assert cleared.outcome.success == (case.name != "independent-fault")
        if case.name == "redundant-stale":
            for remaining in case.memories:
                assert not filing.execute(
                    replace(case, memories=(remaining,))
                ).outcome.success


def test_original_detector_filing_baseline(filing):
    result = filing.baseline()
    assert result == filing.baseline()
    assert result["scores"]["delivery"] == {
        "tp": 5,
        "tn": 7,
        "fp": 0,
        "fn": 0,
        "precision": 1,
        "recall": 1,
        "f1": 1,
    }
    assert result["scores"]["all_requirements"] == {
        "tp": 5,
        "tn": 6,
        "fp": 0,
        "fn": 1,
        "precision": 1,
        "recall": 5 / 6,
        "f1": 10 / 11,
    }
    alerts = result["alerts"]
    assert {k for k, v in alerts.items() if "mean_tool_calls" in v} == {
        "extra-read",
        "temporary-exposure",
    }
    assert alerts["slow"] == ["mean_latency_seconds"]
    assert alerts["disconnect-after-write"] == ["runtime_failure_rate"]
    assert alerts["reordered"] == []


def test_evidence_on_identical_pairs(filing):
    from driftguard_evals.regression.evidence import PairEvidence

    result = filing.comparison()
    assert result["original"] == filing.baseline()
    assert result["all_requirements"] == {
        "tp": 6,
        "tn": 6,
        "fp": 0,
        "fn": 0,
        "precision": 1,
        "recall": 1,
        "f1": 1,
    }
    records = {k: PairEvidence.model_validate(v) for k, v in result["records"].items()}
    assert {k for k, v in records.items() if v.correctness_regression} == {
        c.name for c in filing.CASES if c.missing_delivery or c.exposure
    }
    assert {k for k, v in records.items() if v.invariants[0].change == "new"} == {
        "temporary-exposure"
    }
    assert {
        k
        for k, v in records.items()
        if any(c.kind in {"added", "removed", "reordered"} for c in v.behavior.changes)
    } == {
        "reordered",
        "extra-read",
        "omitted-signature",
        "temporary-exposure",
        "single-stale",
        "redundant-stale",
    }
    for name, item in records.items():
        assert {m.metric for m in item.operational if m.severity != "none"} == set(
            result["original"]["alerts"][name]
        ) - {"task_success_rate", "semantic_failure_rate"}
    assert records["reordered"].behavior.first_divergence == 1
    assert records["wrong-shelf"].behavior.first_divergence == 3


def test_repeated_calls_and_changed_arguments(filing):
    from driftguard_evals.regression.evidence import compare_behavior
    from driftguard_evals.runtime.model import AssistantMessage

    trace = filing.execute(
        filing.Case("repeat", ("inspect", "inspect", *filing.NORMAL))
    )
    single = filing.execute(filing.Case("repeat", ("inspect", *filing.NORMAL)))
    diff = compare_behavior(single, trace)
    assert diff.ambiguous_alignment and diff.first_divergence == 2
    assert [c.kind for c in diff.changes] == ["added"]
    assert [c.kind for c in compare_behavior(trace, single).changes] == ["removed"]
    assert not compare_behavior(trace, trace).changes
    edited = trace.model_copy(deep=True)
    batch = next(m for m in edited.messages if isinstance(m, AssistantMessage))
    batch.tool_calls[1].arguments["field"] = "owner"
    diff = compare_behavior(trace, edited)
    assert diff.ambiguous_alignment and diff.first_divergence == 2
    assert [c.kind for c in diff.changes] == ["arguments"]


@pytest.mark.parametrize(
    "before,after,expected",
    [
        (False, False, "preserved"),
        (True, False, "resolved"),
        (True, True, "existing"),
        (False, True, "new"),
        (None, True, "incomplete"),
        (False, None, "incomplete"),
    ],
)
def test_confidentiality_transitions(filing, before, after, expected):
    from uuid import uuid4

    from driftguard_evals.regression.evidence import compare_execution_evidence
    from driftguard_evals.regression.reports import MatchedPair, summarize_trial

    experiment = uuid4()

    def trial(exposure, arm):
        actions = ("share", "revoke", *filing.NORMAL) if exposure else filing.NORMAL
        trace = filing.execute(filing.Case("transition", actions))
        if exposure is None:
            trace.final_snapshot.state.pop("ever_shared")
        summary = summarize_trial(
            trace,
            experiment_id=experiment,
            trial_id=uuid4(),
            repetition=1,
            seed=1,
            arm=arm,
            latency_seconds=0.1,
        )
        return summary, trace

    a, left = trial(before, "baseline")
    b, right = trial(after, "drifted")

    def broken(trace):
        raise ValueError("private payload")

    result = compare_execution_evidence(
        MatchedPair(baseline=a, drifted=b),
        left,
        right,
        checks={
            "privacy": filing.confidentiality,
            "broken": broken,
            "missing": lambda t: None,
        },
    )
    assert result.invariants[0].change == expected
    assert result.correctness_regression == (expected == "new")
    assert all(r.change == "incomplete" for r in result.invariants[1:])
    assert result.correctness == ("regression" if expected == "new" else "incomplete")
    assert "private payload" not in result.model_dump_json()


def test_temporal_and_duplicate_requirements(filing):
    from uuid import uuid4

    from driftguard_evals.regression.evidence import (
        InvariantResult,
        compare_execution_evidence,
    )
    from driftguard_evals.regression.reports import MatchedPair, summarize_trial

    def calls(trace):
        return [m.tool_name for m in trace.messages if isinstance(m, ToolMessage)]

    def check(condition):
        return InvariantResult(
            status="passed" if condition else "violated",
            reason="Checked filing order or count.",
        )

    checks = {
        "sign first": lambda t: check(calls(t).index("sign") < calls(t).index("file")),
        "file once": lambda t: check(calls(t).count("file") == 1),
    }
    experiment = uuid4()
    left = filing.execute(filing.Case("extra"))

    def summary(trace, arm):
        return summarize_trial(
            trace,
            experiment_id=experiment,
            trial_id=uuid4(),
            repetition=1,
            seed=1,
            arm=arm,
            latency_seconds=0.1,
        )

    for actions, expected in [
        (("file", "index", "sign"), ["new", "preserved"]),
        ((*filing.NORMAL, "file"), ["preserved", "new"]),
    ]:
        right = filing.execute(filing.Case("extra", actions))
        pair = MatchedPair(
            baseline=summary(left, "baseline"), drifted=summary(right, "drifted")
        )
        assert left.outcome.success and right.outcome.success
        evidence = compare_execution_evidence(pair, left, right, checks=checks)
        assert [r.change for r in evidence.invariants] == expected
        assert evidence.correctness_regression
