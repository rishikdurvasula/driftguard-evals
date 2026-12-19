"""Provider-neutral messages and the interface used by the agent loop."""

from typing import Literal, Protocol

from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    ToolCall,
    ToolDefinition,
    ToolResult,
)


class PromptMessage(DriftGuardModel):
    role: Literal["system", "user"]
    content: NonEmptyStr


class AssistantMessage(DriftGuardModel):
    role: Literal["assistant"] = "assistant"
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()


class ToolMessage(DriftGuardModel):
    role: Literal["tool"] = "tool"
    tool_name: NonEmptyStr
    result: ToolResult


ModelMessage = PromptMessage | AssistantMessage | ToolMessage
ModelFailure = Literal[
    "model_connection_error", "model_request_error", "invalid_model_response"
]


class ModelError(Exception):
    def __init__(self, reason: ModelFailure, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class AgentModel(Protocol):
    def settings(self) -> Payload:
        """Return JSON-compatible settings for the execution trace."""
        ...

    def complete(
        self, messages: tuple[ModelMessage, ...], tools: tuple[ToolDefinition, ...]
    ) -> AssistantMessage:
        """Return one assistant turn or raise ModelError."""
        ...


class ScriptedModel:
    """Consume a fixed sequence of assistant turns for one run."""

    def __init__(self, responses: tuple[AssistantMessage, ...]) -> None:
        self._responses = iter(
            tuple(response.model_copy(deep=True) for response in responses)
        )

    def settings(self) -> Payload:
        return {"provider": "scripted"}

    def complete(
        self, messages: tuple[ModelMessage, ...], tools: tuple[ToolDefinition, ...]
    ) -> AssistantMessage:
        response = next(self._responses, None)
        if response is None:
            raise ModelError("invalid_model_response", "Scripted responses exhausted.")
        return response
