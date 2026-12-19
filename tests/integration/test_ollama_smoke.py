"""Opt-in acceptance test exercising a local Ollama installation."""

import os
from pathlib import Path

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.runtime.model import AssistantMessage, ToolMessage
from driftguard_evals.runtime.ollama import OllamaModel
from driftguard_evals.runtime.payment_benchmark import run_payment_benchmark


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("DRIFTGUARD_LIVE_OLLAMA") != "1",
    reason="Set DRIFTGUARD_LIVE_OLLAMA=1 to exercise the local Ollama service.",
)
def test_live_ollama_payment_tool_round_trip():
    path = Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"
    trace = run_payment_benchmark(load_payment_benchmark(path), OllamaModel())
    assert trace.termination_reason == "completed", (
        trace.termination_reason,
        trace.error,
    )
    assert trace.outcome.success, trace.outcome.reason
    assert any(
        isinstance(message, ToolMessage)
        and message.tool_name == "create_payment"
        and message.result.success
        for message in trace.messages
    )
    assert isinstance(trace.messages[-1], AssistantMessage)
    assert not trace.messages[-1].tool_calls
