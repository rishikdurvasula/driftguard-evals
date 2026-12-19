import pytest

from driftguard_evals.environments.base import (
    BaseEnvironment,
    ToolHandler,
)
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.schemas import (
    Outcome,
    Payload,
    Task,
    ToolCall,
    ToolDefinition,
    ToolResult,
)


class CounterEnvironment(BaseEnvironment):
    """Minimal environment for testing shared behavior."""

    def list_tools(self) -> list[ToolDefinition]:
        return [
            ToolDefinition(
                name="increment",
                description="Increment the counter.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
            ),
            ToolDefinition(
                name="get_count",
                description="Return the current counter.",
                parameters={
                    "type": "object",
                    "properties": {},
                },
            ),
        ]

    def _get_handlers(self) -> dict[str, ToolHandler]:
        return {
            "increment": self._increment,
            "get_count": self._get_count,
        }

    def _increment(self, arguments: Payload) -> ToolResult:
        self._state["count"] += 1

        return ToolResult(
            success=True,
            data={"count": self._state["count"]},
        )

    def _get_count(self, arguments: Payload) -> ToolResult:
        return ToolResult(
            success=True,
            data={"count": self._state["count"]},
        )


class CounterEvaluator(BaseEvaluator):
    """Independent evaluator for the counter environment."""

    def evaluate(
        self,
        task: Task,
        state: Payload,
    ) -> Outcome:
        success = state["count"] == task.expected_state["count"]

        return Outcome(
            success=success,
            reason=(
                "Counter matches expected value."
                if success
                else "Counter does not match expected value."
            ),
            actual_state=state,
        )


@pytest.fixture
def env():
    return CounterEnvironment(initial_state={"count": 0})


def test_abstract_environment_cannot_be_instantiated():
    with pytest.raises(TypeError):
        BaseEnvironment(initial_state={})


def test_abstract_evaluator_cannot_be_instantiated():
    with pytest.raises(TypeError):
        BaseEvaluator()


def test_list_tools(env):
    names = {tool.name for tool in env.list_tools()}

    assert names == {"increment", "get_count"}


def test_tool_dispatch(env):
    result = env.execute(ToolCall(name="increment", arguments={}))

    assert result.success is True
    assert result.data["count"] == 1


def test_state_persists_between_calls(env):
    env.execute(ToolCall(name="increment", arguments={}))

    result = env.execute(ToolCall(name="get_count", arguments={}))

    assert result.data["count"] == 1


def test_unknown_tool(env):
    result = env.execute(ToolCall(name="invalid_tool", arguments={}))

    assert result.success is False
    assert result.error is not None
    assert result.error.code == "UNKNOWN_TOOL"


def test_snapshot_captures_current_state(env):
    env.execute(ToolCall(name="increment", arguments={}))

    assert env.snapshot() == {"count": 1}


def test_snapshot_isolation(env):
    snapshot = env.snapshot()

    env.execute(ToolCall(name="increment", arguments={}))

    assert snapshot["count"] == 0
    assert env.snapshot()["count"] == 1


def test_snapshot_mutation_does_not_affect_environment(env):
    snapshot = env.snapshot()
    snapshot["count"] = 999

    assert env.snapshot()["count"] == 0


def test_restore(env):
    snapshot = env.snapshot()

    env.execute(ToolCall(name="increment", arguments={}))

    env.restore(snapshot)

    assert env.snapshot()["count"] == 0


def test_restore_isolation(env):
    snapshot = {"count": 10}

    env.restore(snapshot)
    snapshot["count"] = 999

    assert env.snapshot()["count"] == 10


def test_reset(env):
    env.execute(ToolCall(name="increment", arguments={}))

    env.reset()

    assert env.snapshot()["count"] == 0


def test_initial_state_isolation():
    initial_state = {"count": 5}

    env = CounterEnvironment(initial_state)

    initial_state["count"] = 999

    assert env.snapshot()["count"] == 5

    env.reset()

    assert env.snapshot()["count"] == 5


def test_nested_snapshot_isolation():
    env = CounterEnvironment(
        initial_state={
            "count": 0,
            "metadata": {"history": [1, 2]},
        }
    )

    snapshot = env.snapshot()
    snapshot["metadata"]["history"].append(3)

    assert env.snapshot()["metadata"]["history"] == [1, 2]


def test_deterministic_replay(env):
    snapshot = env.snapshot()

    call = ToolCall(
        name="increment",
        arguments={},
    )

    first_result = env.execute(call)
    first_state = env.snapshot()

    env.restore(snapshot)

    second_result = env.execute(call)
    second_state = env.snapshot()

    assert first_result == second_result
    assert first_state == second_state


@pytest.mark.parametrize(
    "expected_count, expected_success",
    [(0, True), (5, False)],
)
def test_independent_evaluator(
    env,
    expected_count,
    expected_success,
):
    evaluator = CounterEvaluator()

    task = Task(
        task_id="counter_001",
        instruction="Set the counter to the target value.",
        expected_state={"count": expected_count},
    )

    outcome = evaluator.evaluate(
        task,
        env.snapshot(),
    )

    assert outcome.success is expected_success
