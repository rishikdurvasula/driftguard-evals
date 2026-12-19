from pathlib import Path

import pytest

from driftguard_evals.adapters import Scenario, run_scenario
from driftguard_evals.experiments.config import builtin_registry
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.schemas import ToolCall
from driftguard_evals.tracing.snapshots import (
    SnapshotCompatibilityError,
    SnapshotManager,
)

FIXTURES = Path(__file__).resolve().parents[2] / "benchmarks" / "inventory"


def script(*arguments):
    return ScriptedModel(
        (
            AssistantMessage(
                tool_calls=tuple(
                    ToolCall(name="allocate_stock", arguments=arg) for arg in arguments
                )
            ),
            AssistantMessage(content="Finished."),
        )
    )


@pytest.mark.parametrize(
    ("family", "baseline_quantity", "corrected", "error"),
    [
        ("semantic", 20, [{"sku": "A", "quantity": 2}], None),
        ("schema", 8, [{"item": "A", "quantity": 8}], "INVALID_ARGUMENTS"),
        ("business", 8, [{"sku": "A", "quantity": 4}] * 2, "ALLOCATION_LIMIT"),
        ("composed", 20, [{"item": "A", "quantity": 1}] * 2, "INVALID_ARGUMENTS"),
    ],
)
def test_inventory_benchmarks(family, baseline_quantity, corrected, error):
    scenario = Scenario.model_validate_json(
        (FIXTURES / f"inventory_{family}.json").read_bytes()
    )
    adapters = builtin_registry().environments
    baseline_call = {"sku": "A", "quantity": baseline_quantity}
    baseline_trace = run_scenario(scenario, script(baseline_call), adapters=adapters)
    stale = run_scenario(
        scenario, script(baseline_call), drifted=True, adapters=adapters
    )
    repaired = run_scenario(
        scenario, script(*corrected), drifted=True, adapters=adapters
    )
    assert baseline_trace.outcome.success and repaired.outcome.success
    assert not stale.outcome.success
    if error:
        assert stale.messages[3].result.error.code == error
        assert stale.final_snapshot.state == stale.initial_snapshot.state
    else:
        assert stale.messages[3].result.success
        assert stale.messages[3].result.data["units"] == 200
    adapter = adapters["inventory"]
    environment = adapter.environment(scenario.starting_state, scenario.drifted_profile)
    manager = SnapshotManager()
    with pytest.raises(SnapshotCompatibilityError):
        manager.restore(environment, baseline_trace.initial_snapshot)
    manager.restore(environment, stale.initial_snapshot)
    assert environment.snapshot() == stale.initial_snapshot.state
