from pathlib import Path

import pytest

from driftguard_evals.diagnosis.engine import diagnose_trial, diagnosis_blocker
from driftguard_evals.diagnosis.evidence import DiagnosisReport, DiagnosisSettings


@pytest.fixture
def dev(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "examples"))
    import development_diagnosis

    return development_diagnosis


def test_fixture_truth_without_diagnosis(dev):
    for case in dev.CASES:
        original = dev.direct(case)
        assert original.outcome.success == (case.name == "healthy")
        for note in case.notes:
            expected = case.name == "healthy" or (note,) == case.remedy
            assert dev.direct(case, [note]).outcome.success == expected
        if len(case.notes) == 2:
            assert dev.direct(case, case.notes).outcome.success == (
                len(case.remedy) == 2
            )
    interaction = dev.CASES[2]
    assert dev.direct(interaction, [dev.OLD]).final_snapshot.state["signed"] is False
    assert dev.direct(interaction, [dev.SKIP]).final_snapshot.state["shelf"] == "legacy"


def test_matched_study(dev, tmp_path):
    study = dev.study(tmp_path)
    assert study["related_success"] == [True, False]
    for mode, logical, actual, hits, recovered in [
        ("singleton", 14, 23, 6, 2),
        ("bounded", 18, 27, 10, 5),
    ]:
        stats = study["summary"][mode]
        assert stats["logical_evaluations"] == logical
        assert stats["agent_executions"] == actual
        assert stats["model_requests"] == actual * 2
        assert stats["cache_hits"] == stats["reused_controls"] == hits
        assert stats["eligible"] == 8
        assert stats["recovered"] == recovered
        assert stats["individual_unsupported"] == stats["joint_unsupported"] == 0
        assert stats["individual_hits"] == 2
        assert stats["joint_hits"] == recovered - 2
    short = study["rows"]["short-budget"]["bounded"]
    assert "insufficient_budget" in short["reasons"]
    assert short["cost"]["budget_exclusions"] == 1 and not short["joint"]


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("mismatch", "replay_mismatch"),
        ("healthy", "non_reproducing_failure"),
        ("generation", "generation_failure"),
    ],
)
def test_bad_control_stops_before_treatment(dev, tmp_path, mode, reason):
    case = dev.Case("control", (dev.OLD, dev.COPY), replay=mode)
    r = dev.diagnose(tmp_path, case, *dev.prepare(tmp_path, case), 2)
    assert reason in r.findings.reasons
    assert r.findings.cost.replay_slots == 1
    assert r.findings.cost.logical_evaluations == 0
    assert not r.ranked_interventions and not r.findings.exact_failure_control


def test_cap_and_fresh_nonadjacent_interaction(dev, tmp_path):
    case = dev.Case("separated", (dev.OLD, dev.NOISE, dev.COPY))
    archive, trial = dev.prepare(tmp_path, case)
    cache = {}
    limited = dev.diagnose(tmp_path, case, archive, trial, 1, cache=cache)
    assert limited.findings.excluded_by_cap == 2
    assert not limited.findings.joint
    complete = dev.diagnose(tmp_path, case, archive, trial, 3, cache=cache)
    assert complete.findings.joint == (
        (dev.episode(dev.OLD).memory_id, dev.episode(dev.COPY).memory_id),
    )
    assert complete.findings.individual == ()
    assert complete.findings.cost.agent_executions == 2
    assert complete.findings.cost.cache_hits == 10
    assert all(r.effects.independent_pairs == 0 for r in complete.ranked_interventions)
    assert DiagnosisReport.model_validate_json(complete.model_dump_json()) == complete
    legacy = dev.diagnose(tmp_path, case, archive, trial, None)
    assert "findings" not in legacy.model_dump()
    assert DiagnosisReport.model_validate_json(legacy.model_dump_json()) == legacy


def test_unavailable_inputs_and_budget(dev, tmp_path):
    case = dev.Case("odd", (dev.OLD, dev.COPY), budget=5)
    trace = dev.direct(case)
    assert diagnosis_blocker(None) == "missing_snapshots"
    assert (
        diagnosis_blocker(trace, supports_removal=False) == "unsupported_intervention"
    )
    assert diagnosis_blocker(dev.direct(dev.CASES[6])) == "successful_source"
    archive, trial = dev.prepare(tmp_path, case)
    finding = dev.diagnose(tmp_path, case, archive, trial, 1).findings
    assert finding.cost.replay_slots == 4 and finding.cost.budget_exclusions == 1
    assert not finding.joint
    r = diagnose_trial(
        archive,
        trial,
        lambda settings, seed: pytest.fail("no adapter"),
        output_directory=tmp_path / "reports",
        pair_limit=1,
    )
    assert "unsupported_intervention" in r.findings.reasons and not r.replays


def test_no_cache_and_repeated_pilots(dev, tmp_path):
    case = dev.Case("uncached", (dev.OLD, dev.COPY))
    report = dev.diagnose(
        tmp_path,
        case,
        *dev.prepare(tmp_path, case),
        2,
        deterministic_model_key=None,
        settings=DiagnosisSettings(max_replays=12, min_pairs=2),
    )
    cost = report.findings.cost
    assert cost.replay_slots == cost.agent_executions == 12
    assert cost.logical_evaluations == 6
    assert cost.cache_hits == 0 and cost.model_requests == 24
    assert len(report.findings.joint) == 1 and not report.findings.individual
    assert all(r.effects.independent_pairs == 0 for r in report.ranked_interventions)


def test_failed_treatment_cannot_qualify_joint_removal(dev, tmp_path):
    case = dev.Case("partial", (dev.OLD, dev.COPY))
    archive, trial = dev.prepare(tmp_path, case)
    modes = iter(["standard", "generation", "standard", "standard"])
    r = diagnose_trial(
        archive,
        trial,
        lambda settings, seed: dev.Script(next(modes)),
        output_directory=tmp_path / "reports",
        adapters=dev.ADAPTERS,
        pair_limit=1,
    )
    assert r.stopping_reason == "inconclusive"
    assert r.findings.cost.agent_executions == 4
    assert r.findings.cost.model_requests == 7
    assert "generation_failure" in r.findings.reasons
    assert not r.findings.joint and not r.findings.individual
    assert r.findings.cost.pairwise_evaluations == 0


def test_late_mismatch_counts_partial_pilot_without_credit(dev, tmp_path):
    case = dev.Case("late", (dev.OLD,))
    archive, trial = dev.prepare(tmp_path, case)
    modes = iter(["standard", "standard", "mismatch"])
    r = diagnose_trial(
        archive,
        trial,
        lambda settings, seed: dev.Script(next(modes)),
        output_directory=tmp_path / "reports",
        adapters=dev.ADAPTERS,
        pair_limit=2,
        settings=DiagnosisSettings(min_pairs=2),
    )
    assert r.stopping_reason == "inconclusive"
    assert r.findings.cost.replay_slots == 3
    assert r.findings.cost.singleton_evaluations == 1
    assert r.findings.cost.pairwise_evaluations == 0
    assert not r.findings.individual
