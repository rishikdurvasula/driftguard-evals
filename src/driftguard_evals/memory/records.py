"""Structured memory episodes and the trace record of a retrieval decision."""

from typing import Literal
from uuid import UUID, uuid4

from pydantic import Field

from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload

RetrievalPolicy = Literal["memoryless", "recency", "similarity"]


class MemoryProvenance(DriftGuardModel):
    kind: Literal["curated", "experience"]
    source: NonEmptyStr
    task_id: NonEmptyStr | None = None
    behavior_version: NonEmptyStr | None = None


class MemoryEpisode(DriftGuardModel):
    memory_id: UUID = Field(default_factory=uuid4)
    content: NonEmptyStr
    provenance: MemoryProvenance


class MemoryContext(DriftGuardModel):
    policy: RetrievalPolicy
    episodes: tuple[MemoryEpisode, ...] = ()
    rendered_context: str = ""
    embedding_settings: Payload | None = None
