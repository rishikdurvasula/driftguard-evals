from pathlib import Path

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.memory.experience import capture_experience
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import MemoryRetriever, RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.runtime.payment_benchmark import run_payment_benchmark
from driftguard_evals.schemas import ToolCall

BENCHMARK = Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"


def test_memory_retrieved_once_and_trace_records_exact_prompt(tmp_path):
    scenario = load_payment_benchmark(BENCHMARK)
    store = MemoryStore(tmp_path / "memory.sqlite")
    old, recent = (
        MemoryEpisode(
            content=content,
            provenance=MemoryProvenance(kind="curated", source="private-provenance"),
        )
        for content in (
            "Past payment tools accepted cents.",
            "Earlier balance calls returned cents.",
        )
    )
    store.add(old)
    store.add(recent)

    class CountingRetriever(MemoryRetriever):
        calls = 0

        def retrieve(self, query):
            assert query == scenario.instruction
            self.calls += 1
            return super().retrieve(query)

    class ObservingModel(ScriptedModel):
        def complete(self, messages, tools):
            prompt = messages[0].content
            assert prompt.index(recent.content) < prompt.index(old.content)
            assert "private-provenance" not in prompt
            assert "expected_state" not in prompt and "stale" not in prompt
            assert "2500" not in prompt
            assert messages[1].content == scenario.instruction
            if len(messages) == 2:
                store.remove(old.memory_id)
            return super().complete(messages, tools)

    retriever = CountingRetriever(store, RetrievalSettings(policy="recency"))
    call = scenario.baseline.steps[0].call
    model = ObservingModel(
        (AssistantMessage(tool_calls=(call,)), AssistantMessage(content="Done."))
    )
    trace = run_payment_benchmark(scenario, model, memory=retriever)
    assert trace.outcome.success
    assert retriever.calls == 1
    assert trace.memory_context.episodes == (recent, old)
    assert trace.messages[0].content.endswith(trace.memory_context.rendered_context)
    assert ExecutionTrace.model_validate_json(trace.model_dump_json()) == trace


def test_capture_promotion_and_paired_experiment_isolation(tmp_path):
    scenario = load_payment_benchmark(BENCHMARK)
    seed = MemoryStore(tmp_path / "seed.sqlite")
    left = seed.clone(tmp_path / "left.sqlite")
    right = seed.clone(tmp_path / "right.sqlite")
    retrieval = RetrievalSettings(policy="recency")
    call = scenario.baseline.steps[0].call
    responses = (
        AssistantMessage(tool_calls=(ToolCall(name="missing", arguments={}), call)),
        AssistantMessage(content="Done."),
    )

    trace = run_payment_benchmark(
        scenario, ScriptedModel(responses), memory=MemoryRetriever(left, retrieval)
    )
    assert trace.memory_context.episodes == ()
    assert left.list() == ()
    captured = capture_experience(trace)
    assert captured == capture_experience(
        ExecutionTrace.model_validate_json(trace.model_dump_json())
    )
    assert captured.provenance.task_id == scenario.scenario_id
    assert (
        captured.provenance.behavior_version == trace.initial_snapshot.behavior_version
    )
    assert "create_payment" in captured.content and "missing" not in captured.content
    assert "expected_state" not in captured.content
    left.add(captured)

    right_trace = run_payment_benchmark(
        scenario, ScriptedModel(responses), memory=MemoryRetriever(right, retrieval)
    )
    assert right_trace.memory_context.episodes == ()
    assert right.list() == seed.list() == ()
    assert MemoryRetriever(left, retrieval).retrieve(scenario.instruction).episodes == (
        captured,
    )
    assert (
        capture_experience(
            trace.model_copy(update={"termination_reason": "turn_limit"})
        )
        is None
    )
    no_tools = run_payment_benchmark(
        scenario, ScriptedModel((AssistantMessage(content="No payment."),))
    )
    assert capture_experience(no_tools) is None


def test_legacy_trace_loads_without_memory_field(tmp_path):
    scenario = load_payment_benchmark(BENCHMARK)
    model = ScriptedModel((AssistantMessage(content="No payment."),))
    trace = run_payment_benchmark(scenario, model)
    original = trace.model_dump_json(exclude={"memory_context"})
    assert ExecutionTrace.model_validate_json(original) == trace

    memory = MemoryRetriever(MemoryStore(tmp_path / "memory.sqlite"))
    baseline = run_payment_benchmark(
        scenario,
        ScriptedModel((AssistantMessage(content="No payment."),)),
        memory=memory,
    )
    assert baseline.memory_context.policy == "memoryless"
    assert baseline.memory_context.episodes == ()
    assert baseline.messages == trace.messages
