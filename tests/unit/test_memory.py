import io
import json
import sqlite3
from urllib.error import URLError

import pytest

from driftguard_evals.memory.ollama import OllamaEmbedder, OllamaEmbeddingSettings
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import (
    EmbeddingError,
    MemoryRetriever,
    RetrievalSettings,
)
from driftguard_evals.memory.store import MemoryStore


def episode(content):
    return MemoryEpisode(
        content=content, provenance=MemoryProvenance(kind="curated", source="fixture")
    )


class MappingEmbedder:
    def __init__(self, vectors, revision=1):
        self.vectors = vectors
        self.revision = revision
        self.calls = []

    def settings(self):
        return {"provider": "test", "revision": self.revision}

    def embed(self, text):
        self.calls.append(text)
        return self.vectors[text]


def test_store_persists_and_clone_removal_and_replacement_are_isolated(tmp_path):
    path = tmp_path / "seed.sqlite"
    seed = MemoryStore(path)
    old, new = episode("old"), episode("new")
    seed.add(old)
    seed.add(new)
    with pytest.raises(sqlite3.IntegrityError):
        seed.add(old)
    assert MemoryStore(path).list() == (new, old)
    experiment_path = tmp_path / "experiment.sqlite"
    experiment = seed.clone(experiment_path)
    comparison = seed.clone(tmp_path / "comparison.sqlite")
    with pytest.raises(FileExistsError):
        seed.clone(experiment_path)

    changed = old.model_copy(update={"content": "replacement"})
    experiment.replace(changed)
    assert experiment.list() == (new, changed)
    assert experiment.remove(new.memory_id)
    assert not experiment.remove(new.memory_id)
    assert experiment.get(new.memory_id) is None
    assert experiment.get(old.memory_id) == changed
    assert comparison.list() == seed.list() == (new, old)
    with pytest.raises(KeyError):
        experiment.replace(new)


def test_policy_ranking_and_lazy_persistent_embedding_cache(tmp_path):
    path = tmp_path / "seed.sqlite"
    store = MemoryStore(path)
    first, second, third = (episode(value) for value in ("first", "second", "third"))
    for item in (first, second, third):
        store.add(item)
    vectors = {
        "query": (2.0, 0.0),
        "first": (1.0, 0.0),
        "second": (10.0, 0.0),
        "third": (0.0, 5.0),
    }
    embedder = MappingEmbedder(vectors)
    settings = RetrievalSettings(policy="similarity", limit=2)

    assert MemoryRetriever(store, embedder=embedder).retrieve("query").episodes == ()
    recency = MemoryRetriever(
        store, RetrievalSettings(policy="recency", limit=2), embedder=embedder
    )
    assert recency.retrieve("query").episodes == (third, second)
    assert embedder.calls == []

    similarity = MemoryRetriever(store, settings, embedder=embedder)
    assert similarity.retrieve("query").episodes == (second, first)
    assert embedder.calls == ["query", "third", "second", "first"]
    reopened = MappingEmbedder(vectors)
    assert MemoryRetriever(MemoryStore(path), settings, embedder=reopened).retrieve(
        "query"
    ).episodes == (second, first)
    assert reopened.calls == ["query"]

    replacement = third.model_copy(update={"content": "replacement"})
    store.replace(replacement)
    vectors["replacement"] = (-1.0, 0.0)
    assert similarity.retrieve("query").episodes == (second, first)
    assert embedder.calls[-2:] == ["query", "replacement"]

    assert store.remove(second.memory_id)
    store.add(second)
    embedder.calls.clear()
    similarity.retrieve("query")
    assert embedder.calls == ["query", "second"]

    embedder.revision = 2
    embedder.calls.clear()
    assert similarity.retrieve("query").embedding_settings["revision"] == 2
    assert embedder.calls == ["query", "second", "replacement", "first"]


def test_empty_and_disabled_similarity_dont_call_embedder(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite")
    embedder = MappingEmbedder({})
    assert (
        not MemoryRetriever(
            store, RetrievalSettings(policy="similarity"), embedder=embedder
        )
        .retrieve("query")
        .episodes
    )
    store.add(episode("content"))
    assert (
        not MemoryRetriever(
            store, RetrievalSettings(policy="similarity", limit=0), embedder=embedder
        )
        .retrieve("query")
        .episodes
    )
    assert embedder.calls == []


@pytest.mark.parametrize("invalid", [(0.0, 0.0), (float("nan"), 1.0), (1.0,)])
def test_similarity_rejects_invalid_or_mismatched_embeddings(tmp_path, invalid):
    store = MemoryStore(tmp_path / "memory.sqlite")
    store.add(episode("content"))
    embedder = MappingEmbedder({"query": (1.0, 0.0), "content": invalid})
    retrieval = MemoryRetriever(
        store, RetrievalSettings(policy="similarity"), embedder=embedder
    )
    with pytest.raises(EmbeddingError):
        retrieval.retrieve("query")
    embedder.vectors["content"] = (1.0, 0.0)
    assert len(retrieval.retrieve("query").episodes) == 1


def test_ollama_embedder_http_contract(monkeypatch):
    def respond(request, *, timeout):
        assert request.full_url == "http://127.0.0.1:11434/api/embed"
        assert request.method == "POST"
        assert timeout == 2
        assert json.loads(request.data) == {
            "model": "embeddinggemma",
            "input": "memory",
            "truncate": False,
            "dimensions": 2,
        }
        return io.BytesIO(b'{"model":"embeddinggemma","embeddings":[[1,0]]}')

    monkeypatch.setattr("driftguard_evals.memory.ollama.urlopen", respond)
    embedder = OllamaEmbedder(OllamaEmbeddingSettings(timeout_seconds=2, dimensions=2))
    assert embedder.embed("memory") == (1.0, 0.0)


@pytest.mark.parametrize(
    "body",
    [
        b"invalid",
        b'{"embeddings":[]}',
        b'{"embeddings":[[1],[2]]}',
        b'{"embeddings":[[1]]}',
    ],
)
def test_ollama_embedder_rejects_malformed_or_wrong_dimension(monkeypatch, body):
    monkeypatch.setattr(
        "driftguard_evals.memory.ollama.urlopen",
        lambda request, timeout: io.BytesIO(body),
    )
    with pytest.raises(EmbeddingError):
        OllamaEmbedder(OllamaEmbeddingSettings(dimensions=2)).embed("memory")


def test_ollama_embedder_surfaces_connection_failure(monkeypatch):
    def respond(request, *, timeout):
        raise URLError("offline")

    monkeypatch.setattr("driftguard_evals.memory.ollama.urlopen", respond)
    with pytest.raises(EmbeddingError, match="offline"):
        OllamaEmbedder().embed("memory")
