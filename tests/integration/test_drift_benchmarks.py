import random
from pathlib import Path

import pytest
from pydantic import ValidationError

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.environments.payments import PaymentEnvironment
from driftguard_evals.evaluation.payments import PaymentEvaluator
from driftguard_evals.schemas import Task, ToolCall
from driftguard_evals.tracing.snapshots import SnapshotManager

MANIFESTS = Path(__file__).resolve().parents[2] / "benchmarks"
SCENARIOS = [load_payment_benchmark(path) for path in sorted(MANIFESTS.glob("*.json"))]
assert {scenario.scenario_id for scenario in SCENARIOS} == {
    "semantic",
    "schema",
    "business_rule",
    "semantic_and_limit",
    "all_three",
}


@pytest.mark.parametrize(
    "scenario", SCENARIOS, ids=lambda scenario: scenario.scenario_id
)
def test_paired_benchmark(scenario):
    env = PaymentEnvironment(scenario.starting_balances)
    manager = SnapshotManager()
    initial = manager.capture(env)
    evaluator = PaymentEvaluator()

    def evaluate(expected_state):
        return evaluator.evaluate(
            Task(
                task_id=scenario.scenario_id,
                instruction=scenario.instruction,
                expected_state=expected_state.model_dump(mode="json"),
            ),
            env.snapshot(),
        )

    def execute(call, error_code):
        before = env.snapshot()
        result = env.execute(call)
        if error_code is None:
            assert result.success
        else:
            assert not result.success and result.error.code == error_code
            assert env.snapshot() == before

    for step in scenario.baseline.steps:
        execute(step.call, step.error_code)
    assert evaluate(scenario.baseline.expected_state).success

    manager.restore(env, initial)
    env.switch_behavior(scenario.drifted_profile)
    drifted_start = manager.capture(env)
    assert drifted_start.state == initial.state
    assert drifted_start.fingerprint == initial.fingerprint

    for step, error_code in zip(
        scenario.baseline.steps, scenario.stale_error_codes, strict=True
    ):
        execute(step.call, error_code)
    assert not evaluate(scenario.baseline.expected_state).success
    assert evaluate(scenario.stale_expected_state).success

    manager.restore(env, drifted_start)
    for step in scenario.corrected.steps:
        execute(step.call, step.error_code)
    assert evaluate(scenario.corrected.expected_state).success
    assert env.snapshot()["balances"] == scenario.baseline.expected_state.balances
    assert initial.state["transactions"] == drifted_start.state["transactions"] == {}


@pytest.mark.parametrize(
    "scenario", SCENARIOS, ids=lambda scenario: scenario.scenario_id
)
@pytest.mark.parametrize("seed", [7, 42, 100])
def test_seeded_drift_replay(scenario, seed):
    env = PaymentEnvironment(scenario.starting_balances)
    env.switch_behavior(scenario.drifted_profile)
    manager = SnapshotManager()
    initial = manager.capture(env)
    total = sum(scenario.starting_balances.values())
    rng = random.Random(seed)
    recipient_field = scenario.drifted_profile.recipient_field
    unit = 100 if scenario.drifted_profile.amount_unit == "dollars" else 1
    calls = [
        ToolCall(
            name="create_payment",
            arguments={
                "sender": rng.choice(["A", "A", "B", "unknown"]),
                recipient_field: rng.choice(["A", "B", "B"]),
                "amount": rng.choice(
                    [0, 500 // unit, 1000 // unit, 2500 // unit, 400000 // unit]
                ),
                "idempotency_key": rng.choice([None, None, "key1", "key2", "key3"]),
            },
        )
        for _ in range(96)
    ]
    valid_call = scenario.corrected.steps[0].call
    retry = ToolCall(
        name=valid_call.name,
        arguments=valid_call.arguments | {"idempotency_key": "seeded_retry"},
    )
    calls = [retry, retry, *calls]

    def execute_sequence():
        results = []
        for call in calls:
            before = env.snapshot()
            result = env.execute(call)
            results.append(result)
            after = env.snapshot()
            assert sum(after["balances"].values()) == total
            assert all(
                type(value) is int and value >= 0
                for value in after["balances"].values()
            )
            if not result.success or result.data["replayed"]:
                assert after == before
                continue
            number = before["next_transaction_id"]
            transaction_id = f"txn_{number:06d}"
            transaction = after["transactions"][transaction_id]
            assert transaction["transaction_id"] == transaction_id
            assert transaction["amount"] == call.arguments["amount"] * unit
            assert len(after["transactions"]) == len(before["transactions"]) + 1
            assert after["next_transaction_id"] == number + 1
            sender, recipient = transaction["sender"], transaction["recipient"]
            assert (
                after["balances"][sender]
                == before["balances"][sender] - transaction["amount"]
            )
            assert (
                after["balances"][recipient]
                == before["balances"][recipient] + transaction["amount"]
            )
        return results

    first = execute_sequence()
    assert first[0].success and first[1].data["replayed"]
    assert any(not result.success for result in first)
    final = manager.capture(env)
    manager.restore(env, initial)
    assert execute_sequence() == first
    assert env.snapshot() == final.state
    assert manager.capture(env).fingerprint == final.fingerprint


def test_loader_rejects_missing_stale_call_expectations(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text(
        SCENARIOS[0].model_copy(update={"stale_error_codes": ()}).model_dump_json()
    )
    with pytest.raises(ValidationError, match="one stale error expectation"):
        load_payment_benchmark(path)
