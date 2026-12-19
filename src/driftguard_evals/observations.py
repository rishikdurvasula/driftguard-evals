"""Participant-scoped observations for external agents."""

from typing import Literal

from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload

Participant = Literal["assistant", "user"]


class Operation(DriftGuardModel):
    participant: Participant
    call_id: str
    name: NonEmptyStr
    arguments: Payload
    status: Literal[
        "executed", "returned", "error", "rejected", "unresolved", "ambiguous"
    ]
    response: str | None = None
    error: bool | None = None
    state_changed: bool | None = None
