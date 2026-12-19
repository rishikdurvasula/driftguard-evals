"""A complete isolated custom environment using the public DriftGuard SDK."""

from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.schemas import Outcome, ToolCall, ToolDefinition, ToolResult
from driftguard_evals.sdk import (
    BaseEnvironment,
    BaseEvaluator,
    EnvironmentAdapter,
    Scenario,
    SnapshotManager,
    builtin_registry,
    register_environment,
    register_tool,
    run_scenario,
)


class Counter(BaseEnvironment):
    @property
    def environment_type(self):
        return "example_counter"

    def list_tools(self):
        return [definition for definition, _ in self._tools().values()]

    def _get_handlers(self):
        return {name: handler for name, (_, handler) in self._tools().items()}

    def _tools(self):
        definition = ToolDefinition(
            name="increment",
            description="Increment the counter once.",
            parameters={
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        )
        return register_tool({}, definition, self._increment)

    def _increment(self, arguments):
        self._state["counter"] += 1
        return ToolResult(success=True, data={"counter": self._state["counter"]})


class CounterEvaluator(BaseEvaluator):
    def evaluate(self, task, state):
        return Outcome(
            success=state == task.expected_state,
            reason="Compared final counter values.",
            actual_state=state,
        )


def run_example():
    adapter = EnvironmentAdapter(
        "example_counter", "1", lambda state, profile: Counter(state), CounterEvaluator
    )
    registry = register_environment(builtin_registry(), adapter)
    task = Scenario(
        scenario_id="counter-demo",
        environment=adapter.name,
        instruction="Increment the counter.",
        starting_state={"counter": 0},
        baseline_profile={},
        drifted_profile={},
        baseline_expected={"counter": 1},
        drifted_expected={"counter": 1},
    )
    model = ScriptedModel(
        (
            AssistantMessage(tool_calls=(ToolCall(name="increment", arguments={}),)),
            AssistantMessage(content="Done."),
        )
    )
    trace = run_scenario(task, model, adapters=registry.environments)
    environment = adapter.environment(task.starting_state, task.baseline_profile)
    SnapshotManager().restore(environment, trace.final_snapshot)
    assert trace.outcome.success and environment.snapshot() == {"counter": 1}
    return trace


if __name__ == "__main__":
    print(run_example().outcome.model_dump_json())
