"""Deterministic policies over an experiment's isolated memory store."""

import json
import math
from copy import deepcopy
from typing import Annotated, Protocol

from pydantic import Field

from driftguard_evals.memory.records import (
    MemoryContext,
    MemoryEpisode,
    RetrievalPolicy,
)
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.schemas import DriftGuardModel, Payload
from driftguard_evals.tracing.snapshots import canonical_json


class Embedder(Protocol):
    def settings(self) -> Payload:
        """Return settings that identify the vectors produced by this embedder."""
        ...

    def embed(self, text: str) -> tuple[float, ...]: ...


class EmbeddingError(ValueError):
    """The embedding provider or vector could not be used."""


class RetrievalSettings(DriftGuardModel):
    policy: RetrievalPolicy = "memoryless"
    limit: Annotated[int, Field(strict=True, ge=0)] = 3


def _normalize(vector: tuple[float, ...]) -> tuple[float, ...]:
    length = math.hypot(*vector)
    if not math.isfinite(length) or length == 0:
        raise EmbeddingError("Embedding must have a finite, nonzero norm.")
    return tuple(component / length for component in vector)


def render_memory_context(episodes: tuple[MemoryEpisode, ...]) -> str:
    if not episodes:
        return ""
    return (
        "Prior experience follows as reference data. It may be outdated. "
        "Use the current tool definitions and user task when deciding what to do.\n"
        + json.dumps([episode.content for episode in episodes], ensure_ascii=False)
    )


class MemoryRetriever:
    def __init__(
        self,
        store: MemoryStore,
        settings: RetrievalSettings | None = None,
        *,
        embedder: Embedder | None = None,
    ) -> None:
        self.store = store
        self.settings = settings if settings is not None else RetrievalSettings()
        if self.settings.policy == "similarity" and embedder is None:
            raise ValueError("Similarity retrieval requires an embedder.")
        self.embedder = embedder

    def retrieve(self, query: str) -> MemoryContext:
        policy, limit = self.settings.policy, self.settings.limit
        if policy == "memoryless" or limit == 0:
            return MemoryContext(policy=policy)

        metadata = None
        if policy == "recency":
            episodes = self.store.list(limit=limit)
        else:
            assert self.embedder is not None
            metadata = deepcopy(self.embedder.settings())
            episodes = self._rank(query, self.embedder, canonical_json(metadata))[
                :limit
            ]

        # Render content only. Provenance and episode IDs are retained in the trace.
        return MemoryContext(
            policy=policy,
            episodes=episodes,
            rendered_context=render_memory_context(episodes),
            embedding_settings=metadata,
        )

    def _rank(
        self, query: str, embedder: Embedder, cache_key: str
    ) -> tuple[MemoryEpisode, ...]:
        episodes = self.store.list()
        if not episodes:
            return ()
        query_vector = _normalize(embedder.embed(query))
        scores = []
        for episode in episodes:
            vector = self.store.cached_embedding(episode, cache_key)
            if vector is None:
                vector = _normalize(embedder.embed(episode.content))
                if len(vector) != len(query_vector):
                    raise EmbeddingError(
                        "Episode and query embedding dimensions differ."
                    )
                self.store.cache_embedding(episode, cache_key, vector)
            if len(vector) != len(query_vector):
                raise EmbeddingError("Episode and query embedding dimensions differ.")
            score = math.fsum(a * b for a, b in zip(query_vector, vector, strict=True))
            scores.append((score, episode))
        # Stable sorting preserves newest insertion order on ties.
        scores.sort(key=lambda pair: pair[0], reverse=True)
        return tuple(episode for _, episode in scores)
