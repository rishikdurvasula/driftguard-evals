from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StringConstraints,
    model_validator,
)

NonEmptyStr = Annotated[
    str,
    StringConstraints(
        strict=True,
        strip_whitespace=True,
        min_length=1,
    ),
]

Payload = dict[str, JsonValue]
BASELINE_BEHAVIOR_VERSION = "baseline@1"


class DriftGuardModel(BaseModel):
    """Shared configuration for DriftGuard data contracts."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )


class Task(DriftGuardModel):
    """An objective the agent must accomplish."""

    task_id: NonEmptyStr
    instruction: NonEmptyStr
    expected_state: Payload


class ToolCall(DriftGuardModel):
    """A structured action requested by the agent."""

    name: NonEmptyStr
    arguments: Payload


class ToolError(DriftGuardModel):
    """Machine-readable information about a tool failure."""

    code: NonEmptyStr
    message: NonEmptyStr
    retryable: StrictBool = False
    details: Payload = Field(default_factory=dict)


class ToolResult(DriftGuardModel):
    """The result of executing a tool call."""

    success: StrictBool
    data: Payload = Field(default_factory=dict)
    error: ToolError | None = None

    @model_validator(mode="after")
    def validate_result(self) -> Self:
        if self.success and self.error is not None:
            raise ValueError("A successful tool result cannot contain an error.")

        if not self.success and self.error is None:
            raise ValueError("A failed tool result must contain an error.")

        return self


class Outcome(DriftGuardModel):
    """The verified outcome of an agent task."""

    success: StrictBool
    reason: NonEmptyStr
    actual_state: Payload


class ToolDefinition(DriftGuardModel):
    """Describes a tool available to the agent."""

    name: NonEmptyStr
    description: NonEmptyStr
    parameters: Payload


SnapshotFingerprint = Annotated[
    str,
    StringConstraints(
        strict=True,
        pattern=r"^[0-9a-f]{64}$",
    ),
]

SchemaVersion = Annotated[
    int,
    Field(strict=True, gt=0),
]


class EnvironmentSnapshot(DriftGuardModel):
    """Captured environment state with compatibility metadata."""

    snapshot_id: UUID
    environment_type: NonEmptyStr
    schema_version: SchemaVersion
    behavior_version: NonEmptyStr = BASELINE_BEHAVIOR_VERSION
    state: Payload
    fingerprint: SnapshotFingerprint
