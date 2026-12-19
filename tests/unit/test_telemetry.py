import pytest

from driftguard_evals.runtime.telemetry import parse_log, request_telemetry


@pytest.mark.parametrize(
    "line,status",
    [
        ("stop processing: n_tokens = 14, truncated = 0", "negative"),
        ("truncated = 1", "positive"),
        ("truncated=false", "negative"),
        ("truncated = 10", "unavailable"),
        ("not_truncated=1", "unavailable"),
        ("log truncated", "unavailable"),
        ("truncated = 1.5", "unavailable"),
        ("", "unavailable"),
        ("truncated=1, truncated=0", "ambiguous"),
    ],
)
def test_truncation(line, status):
    result = request_telemetry("a", parse_log(line, request_id="a"))
    assert result.truncation.status == status
    assert result.context_shift.status == "unavailable"


def test_request_boundaries_and_missing_identity():
    events = parse_log("truncated=1", request_id="b") + parse_log(
        "context_shift=0", request_id="a"
    )
    assert request_telemetry("a", events).truncation.status == "unavailable"
    assert request_telemetry("b", events).truncation.status == "positive"
    result = request_telemetry("a", events + parse_log("truncated=0"))
    assert result.truncation.status == "ambiguous"
    assert result.context_shift.status == "negative"
    with pytest.raises(ValueError):
        request_telemetry("", events)


def test_provider_conflict_and_independent_shift():
    events = parse_log("slot 1 | context shift - keep 50", request_id="a") + parse_log(
        "truncated = 1", request_id="a"
    )
    result = request_telemetry(
        "a", events, provider={"truncated": False, "context_shift": "false"}
    )
    assert result.truncation.source == "provider"
    assert result.truncation.status == "negative"
    assert result.truncation.log_status == "positive"
    assert result.context_shift.status == "positive"
    assert (
        request_telemetry("a", [], provider={"truncated": 1}).truncation.status
        == "unavailable"
    )
    assert (
        request_telemetry(
            "a", parse_log("context shift", request_id="a")
        ).truncation.status
        == "unavailable"
    )
