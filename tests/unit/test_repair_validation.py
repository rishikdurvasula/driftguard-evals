from driftguard_evals.repair.records import RepairSettings, ValidationSummary
from driftguard_evals.repair.validation import safety_failures


def test_safety_gates_operational_and_execution_cost_increases():
    summary = ValidationSummary(
        pairs=2,
        control_successes=1,
        repaired_successes=1,
        recovered_tasks=1,
        newly_failed_tasks=1,
        operational_failure_increase=0.5,
        mean_added_tool_calls=2,
        mean_added_latency_seconds=3,
        context_exposures=2,
        exposed_control_successes=1,
    )
    strict = RepairSettings(max_added_latency_seconds=2)
    assert len(safety_failures(summary, strict)) == 4
    permissive = RepairSettings(
        max_new_failures=1,
        max_operational_increase=0.5,
        max_added_tool_calls=2,
        max_added_latency_seconds=3,
    )
    assert safety_failures(summary, permissive) == ()
