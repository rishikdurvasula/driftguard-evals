"""Build deterministic promotion candidates from observed tool interactions."""

from collections.abc import Iterator
from uuid import uuid5

from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ToolMessage
from driftguard_evals.schemas import Payload, ToolCall
from driftguard_evals.tracing.snapshots import canonical_json


def capture_experience(trace: ExecutionTrace) -> MemoryEpisode | None:
    """Capture a completed run's successful tool observations without writing to storage.

    To promote the candidate, explicitly add it to a corpus for subsequent runs.
    """
    if trace.termination_reason != "completed":
        return None

    calls: Iterator[ToolCall] = iter(())
    observations: list[Payload] = []
    for message in trace.messages:
        if isinstance(message, AssistantMessage):
            calls = iter(message.tool_calls)
        elif isinstance(message, ToolMessage):
            call = next(calls, None)
            if call is None or call.name != message.tool_name:
                raise ValueError("Trace tool result does not match its assistant call.")
            if message.result.success:
                observations.append(
                    {
                        "call": call.model_dump(mode="json"),
                        "result": message.result.data,
                    }
                )
    if not observations:
        return None

    snapshot = trace.initial_snapshot
    return MemoryEpisode(
        memory_id=uuid5(snapshot.snapshot_id, "driftguard:experience:v1"),
        content=canonical_json({"observations": observations}),
        provenance=MemoryProvenance(
            kind="experience",
            source=str(snapshot.snapshot_id),
            task_id=trace.task.task_id,
            behavior_version=snapshot.behavior_version,
        ),
    )
