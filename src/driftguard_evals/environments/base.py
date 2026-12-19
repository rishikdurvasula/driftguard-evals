from abc import ABC, abstractmethod
from collections.abc import Callable
from copy import deepcopy
from typing import ClassVar

from driftguard_evals.schemas import (
    BASELINE_BEHAVIOR_VERSION,
    Payload,
    ToolCall,
    ToolDefinition,
    ToolError,
    ToolResult,
)

ToolHandler = Callable[[Payload], ToolResult]


class BaseEnvironment(ABC):
    """Shared foundation for DriftGuard environments."""

    schema_version: ClassVar[int] = 1

    def __init__(self, initial_state: Payload) -> None:
        self._initial_state = deepcopy(initial_state)
        self._state = deepcopy(initial_state)

    @abstractmethod
    def list_tools(self) -> list[ToolDefinition]:
        """Return the tools available in this environment."""
        ...

    @property
    def behavior_version(self) -> str:
        """Identify the currently active execution semantics."""
        return BASELINE_BEHAVIOR_VERSION

    @property
    def environment_type(self) -> str:
        return f"{type(self).__module__}.{type(self).__qualname__}"

    @abstractmethod
    def _get_handlers(self) -> dict[str, ToolHandler]:
        """Map tool names to their corresponding handlers."""
        ...

    def execute(self, call: ToolCall) -> ToolResult:
        """Dispatch a tool call to its registered handler."""

        handlers = self._get_handlers()
        handler = handlers.get(call.name)

        if handler is None:
            return ToolResult(
                success=False,
                error=ToolError(
                    code="UNKNOWN_TOOL",
                    message=f"Unknown tool: {call.name}",
                    retryable=False,
                    details={"tool_name": call.name},
                ),
            )

        result = handler(deepcopy(call.arguments))

        return result.model_copy(deep=True)

    def snapshot(self) -> Payload:
        """Return an isolated copy of the current state."""

        return deepcopy(self._state)

    def restore(self, snapshot: Payload) -> None:
        """Restore the environment to a captured state."""

        self._state = deepcopy(snapshot)

    def reset(self) -> None:
        """Restore the original environment state."""

        self._state = deepcopy(self._initial_state)
