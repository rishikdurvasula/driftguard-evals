"""Original synthetic fragments of the v2 text schema, never benchmark scores."""

import json

import pytest

from driftguard_evals.integrations.tau import (
    REVISION,
    compare_external_runs,
    read_tau_results,
)


@pytest.fixture
def artifact():
    return {
        "info": {
            "git_commit": REVISION,
            "language": "en",
            "agent_info": {"implementation": "toy"},
            "user_info": {"implementation": "customer"},
            "environment_info": {"domain_name": "retail", "policy": "Example"},
            "num_trials": 1,
            "max_steps": 8,
            "max_errors": 2,
            "seed": 5,
            "communicate_scoring": {"scorer": "substring"},
        },
        "tasks": [{"id": "toy", "evaluation_criteria": {"reward_basis": ["DB"]}}],
        "simulations": [
            {
                "id": "sample",
                "mode": "half_duplex",
                "task_id": "toy",
                "trial": 0,
                "seed": 7,
                "duration": 1.5,
                "termination_reason": "user_stop",
                "messages": [],
                "reward_info": {
                    "reward": 1,
                    "reward_breakdown": {"DB": 1},
                    "reward_basis": ["DB"],
                },
            }
        ],
    }


def read(root, data, rev="A"):
    path = root / (rev + ".json")
    path.write_text(json.dumps(data))
    return read_tau_results(path, revision=rev)


def operation(role="assistant", ident="one", status="executed", error=False):
    return [
        {
            "role": role,
            "tool_calls": [
                {
                    "id": ident,
                    "name": "view",
                    "arguments": {"page": 1},
                    "requestor": role,
                }
            ],
        },
        {
            "role": "tool",
            "requestor": role,
            "id": ident,
            "execution_status": status,
            "content": "ok",
            "error": error,
        },
    ]


@pytest.mark.parametrize(
    "start,end,expected",
    [
        (1, 1, "preserved"),
        (1, 0, "new_failure"),
        (0, 1, "recovered"),
        (0, 0, "persistent_failure"),
        (1, None, "unscored"),
    ],
)
def test_scores(tmp_path, artifact, start, end, expected):
    sim = artifact["simulations"][0]
    sim["reward_info"]["reward"] = start
    a = read(tmp_path, artifact)
    assert a.executions[0].reward_info == sim["reward_info"]
    if end is None:
        del sim["reward_info"]
    else:
        sim["reward_info"]["reward"] = end
    b = read(tmp_path, artifact, "B")
    (row,) = compare_external_runs(a, b)
    assert row.outcome == expected
    assert row.reward_delta == (None if end is None else end - start)
    assert not row.behavior["assistant"].changes


def test_partial_and_duplicate(tmp_path, artifact):
    a = read(tmp_path, artifact)
    artifact["simulations"] *= 2
    with pytest.raises(ValueError, match="Duplicate"):
        read(tmp_path, artifact)
    artifact["simulations"] = []
    artifact["info"]["num_trials"] = 2
    partial = read(tmp_path, artifact, "B")
    assert partial.missing == (("toy", 0), ("toy", 1))
    assert [r.outcome for r in compare_external_runs(a, partial)] == [
        "unmatched",
        "missing",
    ]


@pytest.mark.parametrize(
    "field",
    ["task", "seed", "user_info", "communicate_scoring", "max_steps", "max_errors"],
)
def test_compatibility(tmp_path, artifact, field):
    a = read(tmp_path, artifact)
    if field == "task":
        artifact["tasks"][0]["instruction"] = "changed"
    elif field == "seed":
        artifact["simulations"][0]["seed"] = None
    elif isinstance(artifact["info"][field], dict):
        artifact["info"][field]["revision"] = "different"
    else:
        artifact["info"][field] += 1
    (row,) = compare_external_runs(a, read(tmp_path, artifact, "B"))
    assert row.outcome == "incompatible" and row.behavior is None


def test_events(tmp_path, artifact):
    sim = artifact["simulations"][0]
    sim["messages"] = (
        operation()
        + operation("user")
        + operation(ident="b", status="rejected", error=True)
        + operation(ident="c", error=True)
        + operation(ident="d")[:1]
    )
    a = read(tmp_path, artifact)
    ops = a.executions[0].operations
    assert [o.status for o in ops] == [
        "executed",
        "executed",
        "rejected",
        "error",
        "unresolved",
    ]
    assert ops[0].state_changed is None and ops[2].state_changed is False
    (same,) = compare_external_runs(a, a)
    assert all(not b.changes for b in same.behavior.values())
    sim["messages"][0]["tool_calls"][0]["arguments"]["page"] = 2
    sim["messages"][1]["content"] = "changed"
    (row,) = compare_external_runs(a, read(tmp_path, artifact, "B"))
    assert row.incomplete_operations
    assert row.behavior["assistant"].first_divergence == 1
    assert row.behavior["assistant"].ambiguous_alignment
    assert {c.kind for c in row.behavior["assistant"].changes} == {
        "arguments",
        "result",
    }
    assert not row.behavior["user"].changes


def test_ambiguous_and_unavailable(tmp_path, artifact):
    sim = artifact["simulations"][0]
    sim["messages"] = operation() + operation()
    a = read(tmp_path, artifact)
    assert all(o.status == "ambiguous" for o in a.executions[0].operations)
    assert len(a.executions[0].orphan_responses) == 2
    sim.pop("messages")
    sim["termination_reason"] = "infrastructure_error"
    (row,) = compare_external_runs(a, read(tmp_path, artifact, "B"))
    assert (
        row.outcome == "infrastructure"
        and row.behavior is None
        and row.incomplete_operations
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("git_commit", "other"),
        ("language", "fr"),
        ("mode", "full_duplex"),
        ("duration", -1),
        ("reward_info", {"reward": True}),
    ],
)
def test_unsupported(tmp_path, artifact, key, value):
    target = artifact["info"] if key in artifact["info"] else artifact["simulations"][0]
    target[key] = value
    with pytest.raises(ValueError, match="v2.0.0"):
        read(tmp_path, artifact)


def test_state_binding(tmp_path, artifact):
    artifact["simulations"][0]["messages"] = operation()
    a = read(tmp_path, artifact)
    assert a.executions[0].operations[0].state_changed is None
    check = {"participant": "assistant", "call_id": "one", "before": "x", "after": "y"}
    path = tmp_path / "state.json"
    evidence = {"sha256": a.sha256, "simulation_id": "sample", "checks": [check]}
    path.write_text(json.dumps(evidence))
    run = read_tau_results(a.source, revision="A", state=path)
    assert run.executions[0].operations[0].state_changed is True
    for bad in (
        {"sha256": "other"},
        {"simulation_id": "other"},
        {"checks": [check, check]},
        {"checks": [dict(check, participant="user")]},
    ):
        path.write_text(json.dumps(evidence | bad))
        with pytest.raises(ValueError, match="evidence"):
            read_tau_results(a.source, revision="A", state=path)


def test_no_trial_inference(tmp_path, artifact):
    a = read(tmp_path, artifact)
    sim = artifact["simulations"][0]
    sim.pop("trial")
    b = read(tmp_path, artifact, "B")
    assert [(r.trial, r.outcome) for r in compare_external_runs(a, b)] == [
        (None, "unmatched"),
        (0, "unmatched"),
    ]


def test_changed_policy_and_removed_write(tmp_path, artifact):
    sim = artifact["simulations"][0]
    sim["messages"] = operation()
    a = read(tmp_path, artifact)
    sim["messages"] = []
    sim["reward_info"]["reward"] = 0
    (row,) = compare_external_runs(a, read(tmp_path, artifact, "B"))
    assert row.behavior["assistant"].changes[0].kind == "removed"
    assert "page" not in row.model_dump_json()
    sim["policy"] = "replacement"
    assert (
        compare_external_runs(a, read(tmp_path, artifact, "B"))[0].outcome
        == "incompatible"
    )
