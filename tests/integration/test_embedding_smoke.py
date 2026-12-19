"""Deferred local Ollama embedding acceptance test."""

import math
import os

import pytest

from driftguard_evals.memory.ollama import OllamaEmbedder
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import MemoryRetriever, RetrievalSettings
from driftguard_evals.memory.store import MemoryStore


@pytest.mark.live
@pytest.mark.skipif(
    os.getenv("DRIFTGUARD_LIVE_EMBEDDINGS") != "1",
    reason="Set DRIFTGUARD_LIVE_EMBEDDINGS=1 after installing the local embedding model.",
)
def test_live_ollama_embedding_and_memory_retrieval(tmp_path):
    embedder = OllamaEmbedder()
    vector = embedder.embed("A payment transfers funds between accounts.")
    assert vector and math.hypot(*vector) > 0

    store = MemoryStore(tmp_path / "memory.sqlite")
    provenance = MemoryProvenance(kind="curated", source="embedding smoke fixture")
    relevant = MemoryEpisode(
        content="A payment transfers funds between accounts.", provenance=provenance
    )
    store.add(relevant)
    store.add(
        MemoryEpisode(
            content="A telescope collects light from distant stars.",
            provenance=provenance,
        )
    )
    retriever = MemoryRetriever(
        store, RetrievalSettings(policy="similarity", limit=1), embedder=embedder
    )
    assert retriever.retrieve(relevant.content).episodes == (relevant,)
