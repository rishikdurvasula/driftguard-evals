import io
import json
from pathlib import Path

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.environments.payments import (
    PaymentBehaviorProfile,
    PaymentEnvironment,
)
from driftguard_evals.runtime.agent import ExecutionTrace, RunLimits
from driftguard_evals.runtime.model import (
    AssistantMessage,
    ModelError,
    ScriptedModel,
    ToolMessage,
)
from driftguard_evals.runtime.ollama import OllamaModel
from driftguard_evals.runtime.payment_benchmark import run_payment_benchmark
from driftguard_evals.schemas import ToolCall
from driftguard_evals.tracing.snapshots import SnapshotManager

BENCHMARKS = Path(__file__).resolve().parents[2] / "benchmarks"
SCENARIOS = [load_payment_benchmark(path) for path in sorted(BENCHMARKS.glob("*.json"))]
SEMANTIC = load_payment_benchmark(BENCHMARKS / "semantic.json")
FINISH = AssistantMessage(content="Finished.")


@pytest.mark.parametrize(
    "scenario", SCENARIOS, ids=lambda scenario: scenario.scenario_id
)
@pytest.mark.parametrize("drifted", [False, True])
def test_payment_agent_matches_reference_ledger_and_can_replay(scenario, drifted):
    reference = scenario.corrected if drifted else scenario.baseline
    calls = tuple(step.call for step in reference.steps)
    model = ScriptedModel((AssistantMessage(tool_calls=calls), FINISH))
    trace = run_payment_benchmark(scenario, model, drifted=drifted)

    assert trace.termination_reason == "completed"
    assert trace.outcome.success
    assert trace.messages[-1] == FINISH
    assert ExecutionTrace.model_validate_json(trace.model_dump_json()) == trace

    profile = PaymentBehaviorProfile.model_validate(trace.behavior_profile)
    environment = PaymentEnvironment(scenario.starting_balances, profile=profile)
    manager = SnapshotManager()
    manager.restore(environment, trace.initial_snapshot)
    recorded_turn = trace.messages[2]
    assert isinstance(recorded_turn, AssistantMessage)
    for call, feedback in zip(
        recorded_turn.tool_calls, trace.messages[3:-1], strict=True
    ):
        assert isinstance(feedback, ToolMessage)
        assert environment.execute(call) == feedback.result
    assert manager.capture(environment).fingerprint == trace.final_snapshot.fingerprint


def test_results_are_fed_back_in_order_without_evaluator_or_reference_data():
    calls = (
        ToolCall(name="missing_tool", arguments={}),
        ToolCall(
            name="create_payment",
            arguments={"sender": "A", "recipient": "B", "amount": 2500},
        ),
        ToolCall(name="get_balance", arguments={"account_id": "B"}),
    )

    class ObservingModel(ScriptedModel):
        def complete(self, messages, tools):
            assert {tool.name for tool in tools} == {
                "create_payment",
                "get_balance",
                "get_transaction",
            }
            if len(messages) == 2:
                assert messages[1].content == SEMANTIC.instruction
                for message in messages:
                    assert set(message.model_dump()) == {"role", "content"}
            else:
                unknown, payment, balance = messages[-3:]
                assert unknown.result.error.code == "UNKNOWN_TOOL"
                assert payment.result.data["transaction"]["amount"] == 2500
                assert balance.result.data["balance"] == 52500
            return super().complete(messages, tools)

    model = ObservingModel((AssistantMessage(tool_calls=calls), FINISH))
    trace = run_payment_benchmark(SEMANTIC, model)
    assert trace.outcome.success
    assert trace.termination_reason == "completed"


def test_successful_tool_call_can_fail_task_evaluation_under_drift():
    old_call = SEMANTIC.baseline.steps[0].call
    model = ScriptedModel((AssistantMessage(tool_calls=(old_call,)), FINISH))
    trace = run_payment_benchmark(SEMANTIC, model, drifted=True)
    assert trace.termination_reason == "completed"
    assert trace.messages[3].result.success
    assert not trace.outcome.success


@pytest.mark.parametrize(
    ("limits", "batch_size", "reason", "transactions"),
    [
        (RunLimits(max_tool_calls=1), 2, "tool_call_limit", 0),
        (RunLimits(max_turns=1), 1, "turn_limit", 1),
        (RunLimits(max_tool_calls=1), 1, "completed", 1),
    ],
)
def test_execution_budgets(limits, batch_size, reason, transactions):
    call = SEMANTIC.baseline.steps[0].call
    model = ScriptedModel((AssistantMessage(tool_calls=(call,) * batch_size), FINISH))
    trace = run_payment_benchmark(SEMANTIC, model, limits=limits)
    assert trace.termination_reason == reason
    assert len(trace.final_snapshot.state["transactions"]) == transactions


@pytest.mark.parametrize("responses", [(), (AssistantMessage(content=" "),)])
def test_invalid_or_missing_assistant_reply(responses):
    trace = run_payment_benchmark(SEMANTIC, ScriptedModel(responses))
    assert trace.termination_reason == "invalid_model_response"
    assert trace.initial_snapshot.state == trace.final_snapshot.state
    assert not trace.outcome.success


def test_connection_failure_after_tool_execution_preserves_partial_trace():
    class DisconnectingModel(ScriptedModel):
        def complete(self, messages, tools):
            if len(messages) > 2:
                raise ModelError("model_connection_error", "Disconnected.")
            return super().complete(messages, tools)

    call = SEMANTIC.baseline.steps[0].call
    model = DisconnectingModel((AssistantMessage(tool_calls=(call,)),))
    trace = run_payment_benchmark(SEMANTIC, model)
    assert trace.termination_reason == "model_connection_error"
    assert trace.error == "Disconnected."
    assert trace.messages[-1].result.success
    assert trace.outcome.success


def test_unexpected_tool_exception_stops_remaining_batch(monkeypatch):
    def fail(self, arguments):
        raise RuntimeError("broken tool")

    monkeypatch.setattr(PaymentEnvironment, "_create_payment", fail)
    call = SEMANTIC.baseline.steps[0].call
    trace = run_payment_benchmark(
        SEMANTIC, ScriptedModel((AssistantMessage(tool_calls=(call, call)), FINISH))
    )
    assert trace.termination_reason == "tool_execution_error"
    assert trace.error == "RuntimeError: broken tool"
    assert trace.messages[-1].result.error.code == "TOOL_EXECUTION_ERROR"
    assert len(trace.messages) == 4


def test_mocked_ollama_round_trip_under_drift(monkeypatch):
    requests = []

    def respond(request, *, timeout):
        body = json.loads(request.data)
        requests.append(body)
        payment = next(
            tool["function"]
            for tool in body["tools"]
            if tool["function"]["name"] == "create_payment"
        )
        assert "whole dollars" in payment["description"]
        if len(requests) == 1:
            assert [message["role"] for message in body["messages"]] == [
                "system",
                "user",
            ]
            assert body["messages"][1]["content"] == SEMANTIC.instruction
            reply = {
                "tool_calls": [
                    {
                        "function": {
                            "name": "create_payment",
                            "arguments": {
                                "sender": "A",
                                "recipient": "B",
                                "amount": 25,
                            },
                        }
                    }
                ]
            }
        else:
            feedback = body["messages"][-1]
            assert feedback["role"] == "tool"
            assert feedback["tool_name"] == "create_payment"
            assert (
                json.loads(feedback["content"])["data"]["transaction"]["amount"] == 2500
            )
            reply = {"content": "Payment complete."}
        return io.BytesIO(
            json.dumps(
                {
                    "done": True,
                    "message": {"role": "assistant", **reply},
                }
            ).encode()
        )

    monkeypatch.setattr("driftguard_evals.runtime.ollama.urlopen", respond)
    trace = run_payment_benchmark(SEMANTIC, OllamaModel(), drifted=True)
    assert trace.termination_reason == "completed"
    assert trace.outcome.success
    assert len(requests) == 2
