from uuid import uuid4

import pytest
from pydantic import ValidationError

from driftguard_evals.regression.reports import (
    DetectionSettings,
    MatchedPair,
    SeverityThreshold,
    TrialSummary,
    compare,
    paired_success_evidence,
)


def pair(before, after, *, unit=None, provider="synthetic", latency=(0, 0)):
    experiment_id = uuid4()
    summaries = []
    for arm, success, duration in zip(
        ("baseline", "drifted"), (before, after), latency, strict=True
    ):
        trial_id = uuid4()
        summaries.append(
            TrialSummary(
                experiment_id=experiment_id,
                trial_id=trial_id,
                task_id="task",
                repetition=1,
                seed=42,
                arm=arm,
                model_settings={"provider": provider},
                initial_fingerprint="ledger",
                trace_path=f"{experiment_id}/{trial_id}.json",
                retrieved_memory_ids=(),
                success=success,
                tool_calls=0,
                tool_failures=0,
                semantic_failure=False,
                termination_reason="completed",
                latency_seconds=duration,
            )
        )
    return MatchedPair(
        baseline=summaries[0], drifted=summaries[1], independent_unit=unit
    )


@pytest.mark.parametrize(
    ("before", "after", "status", "p_value"),
    [
        (True, False, "supports_regression", 1 / 256),
        (False, True, "not_significant", 1),
        (True, True, "not_significant", 1),
    ],
)
def test_exact_paired_success_evidence(before, after, status, p_value):
    pairs = [pair(before, after, unit=str(i)) for i in range(8)]
    result = paired_success_evidence(pairs, minimum=8, alpha=0.05)
    assert result.status == status
    assert result.independent_pairs == 8
    assert result.p_value == p_value


def test_mixed_pairs_and_insufficient_samples():
    pairs = [
        *(pair(True, False, unit=f"loss{i}") for i in range(4)),
        pair(False, True, unit="gain"),
        *(pair(True, True, unit=f"tie{i}") for i in range(3)),
    ]
    evidence = paired_success_evidence(pairs, minimum=8, alpha=0.05)
    assert evidence.p_value == 6 / 32
    assert evidence.baseline_only_successes == 4
    assert evidence.drifted_only_successes == 1
    assert evidence.status == "not_significant"
    insufficient = paired_success_evidence(pairs[:-1], minimum=8, alpha=0.05)
    assert insufficient.status == "insufficient_evidence"
    assert insufficient.p_value is None


def test_repeated_scripted_and_undeclared_pairs_do_not_inflate_inference():
    pairs = [pair(True, False, unit=str(i), provider="scripted") for i in range(20)]
    result = paired_success_evidence([*pairs, pair(True, False)], minimum=1, alpha=0.05)
    assert result.independent_pairs == 0
    assert result.status == "insufficient_evidence"
    assert result.p_value is None
    duplicate = pair(True, False, unit="same-unit")
    with pytest.raises(ValueError, match="Duplicate independent unit"):
        paired_success_evidence([duplicate, duplicate], minimum=1, alpha=0.05)


def test_severity_is_thresholded_and_does_not_infer_from_missing_tool_rate():
    settings = DetectionSettings(
        thresholds={
            "task_success_rate": SeverityThreshold(warning=0.25, critical=0.75),
            "tool_failure_rate": SeverityThreshold(warning=0.10, critical=0.50),
            "mean_latency_seconds": SeverityThreshold(warning=0.30, critical=0.50),
        }
    )
    inputs = (
        pair(True, False, latency=(0.8, 1.1)),
        pair(True, True, latency=(0.8, 1.5)),
    )
    result = compare(inputs, settings, alpha=0.05)
    metrics = {metric.metric: metric for metric in result.metrics}
    assert metrics["task_success_rate"].severity == "warning"
    assert metrics["mean_latency_seconds"].severity == "critical"
    assert metrics["tool_failure_rate"].unfavorable_delta is None
    assert result.severity == "critical"
    assert result.evidence.status == "insufficient_evidence"
    no_regression = compare(
        (pair(True, True, latency=(0.8, 0.2)),), settings, alpha=0.05
    )
    assert no_regression.severity == "none"
    assert no_regression.evidence.status == "insufficient_evidence"


def test_severity_threshold_requires_increasing_boundaries():
    with pytest.raises(ValidationError, match="lower than critical"):
        SeverityThreshold(warning=0.5, critical=0.5)


def test_nonsignificance_is_distinct_from_evidence_against_practical_regression():
    pairs = [pair(True, True, unit=str(i)) for i in range(1000)]
    small = paired_success_evidence(
        pairs[:8], minimum=8, alpha=0.025, practical_margin=0.1
    )
    large = paired_success_evidence(pairs, minimum=8, alpha=0.025, practical_margin=0.1)
    assert small.status == large.status == "not_significant"
    assert small.supports_no_practical_regression is False
    assert large.supports_no_practical_regression is True
    assert large.upper_success_loss_bound < 0.1
