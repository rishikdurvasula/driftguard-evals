"""Bounded tool execution and structured traces for offline reconstruction."""

from copy import deepcopy
from typing import Literal
from uuid import UUID

from pydantic import ValidationError

from driftguard_evals.environments.base import BaseEnvironment
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import MemoryRetriever
from driftguard_evals.runtime.model import (
    AgentModel,
    AssistantMessage,
    ModelError,
    ModelFailure,
    ModelMessage,
    PromptMessage,
    ToolMessage,
)
from driftguard_evals.schemas import (
    DriftGuardModel,
    EnvironmentSnapshot,
    Outcome,
    Payload,
    SchemaVersion,
    Task,
    ToolDefinition,
    ToolError,
    ToolResult,
)
from driftguard_evals.tracing.snapshots import SnapshotManager
from driftguard_evals.trust.policy import TrustPolicy
from driftguard_evals.trust.records import TrustTrace

TerminationReason = Literal[
    "completed", "turn_limit", "tool_call_limit", "tool_execution_error", ModelFailure
]


class RunLimits(DriftGuardModel):
    max_turns: SchemaVersion = 8
    max_tool_calls: SchemaVersion = 16


class ExecutionTrace(DriftGuardModel):
    trace_version: Literal[1] = 1
    task: Task
    model_settings: Payload
    behavior_profile: Payload | None
    limits: RunLimits
    tools: tuple[ToolDefinition, ...]
    messages: tuple[ModelMessage, ...]
    initial_snapshot: EnvironmentSnapshot
    final_snapshot: EnvironmentSnapshot
    termination_reason: TerminationReason
    error: str | None = None
    outcome: Outcome
    memory_context: MemoryContext | None = None
    trust: TrustTrace | None = None
    model_calls: int | None = None


def run_agent(
    task: Task,
    environment: BaseEnvironment,
    evaluator: BaseEvaluator,
    model: AgentModel,
    *,
    limits: RunLimits | None = None,
    behavior_profile: Payload | None = None,
    memory: MemoryRetriever | None = None,
    fixed_memory: MemoryContext | None = None,
    system_prompt: str | None = None,
    trust_policy: TrustPolicy | None = None,
    trust_recency_order: tuple[UUID, ...] = (),
) -> ExecutionTrace:
    """Run against a caller-owned environment and evaluate its final ledger."""
    limits = limits if limits is not None else RunLimits()
    task = task.model_copy(deep=True)
    model_settings = deepcopy(model.settings())
    behavior_profile = deepcopy(behavior_profile)
    snapshots = SnapshotManager()
    initial = snapshots.capture(environment)
    tools = tuple(tool.model_copy(deep=True) for tool in environment.list_tools())
    if memory is not None and fixed_memory is not None:
        raise ValueError("Choose retrieval or a fixed memory context.")
    memory_context = (
        memory.retrieve(task.instruction) if memory is not None else fixed_memory
    )
    trust = None
    if trust_policy is not None and memory_context is not None:
        recency = (
            tuple(episode.memory_id for episode in memory.store.list())
            if memory is not None and memory_context.episodes
            else trust_recency_order
        )
        memory_context, trust = trust_policy.apply(
            task.instruction,
            memory_context,
            tools,
            environment.behavior_version,
            recency,
        )
    system_prompt = (
        system_prompt
        if system_prompt is not None
        else (
            "Use the available tools to complete the user task. "
            "Follow their current definitions and report the result when finished."
        )
    )
    if memory_context is not None and memory_context.rendered_context:
        system_prompt += "\n\n" + memory_context.rendered_context
    messages: list[ModelMessage] = [
        PromptMessage(role="system", content=system_prompt),
        PromptMessage(role="user", content=task.instruction),
    ]
    calls_executed = 0
    model_calls = 0
    reason: TerminationReason = "turn_limit"
    error = None

    for _ in range(limits.max_turns):
        try:
            model_calls += 1
            reply = model.complete(deepcopy(tuple(messages)), deepcopy(tools))
            if not isinstance(reply, AssistantMessage):
                raise ModelError("invalid_model_response", "Invalid assistant message.")
            reply = AssistantMessage.model_validate(reply.model_dump())
            if not reply.tool_calls and not reply.content.strip():
                raise ModelError("invalid_model_response", "Empty assistant response.")
        except ModelError as exc:
            reason, error = exc.reason, str(exc)
            break
        except ValidationError:
            reason, error = "invalid_model_response", "Invalid assistant message."
            break

        messages.append(reply)
        if not reply.tool_calls:
            reason = "completed"
            break
        # A batch that would exceed the budget has no execution side effects.
        if calls_executed + len(reply.tool_calls) > limits.max_tool_calls:
            reason = "tool_call_limit"
            break

        for call in reply.tool_calls:
            try:
                result = environment.execute(call.model_copy(deep=True))
            except Exception as exc:  # noqa: BLE001 - third-party tool boundary
                reason = "tool_execution_error"
                error = f"{type(exc).__name__}: {exc}"
                result = ToolResult(
                    success=False,
                    error=ToolError(code="TOOL_EXECUTION_ERROR", message=error),
                )
            messages.append(
                ToolMessage(tool_name=call.name, result=result.model_copy(deep=True))
            )
            calls_executed += 1
            if reason == "tool_execution_error":
                break
        if reason == "tool_execution_error":
            break

    final = snapshots.capture(environment)
    return ExecutionTrace(
        task=task,
        model_settings=model_settings,
        behavior_profile=behavior_profile,
        limits=limits,
        tools=tools,
        messages=tuple(messages),
        initial_snapshot=initial,
        final_snapshot=final,
        termination_reason=reason,
        error=error,
        outcome=evaluator.evaluate(task.model_copy(deep=True), deepcopy(final.state)),
        memory_context=memory_context,
        trust=trust,
        model_calls=model_calls,
    )
