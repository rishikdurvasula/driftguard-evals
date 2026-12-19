"""Local embedding adapter for Ollama's non-streaming embed endpoint."""

import json
from http.client import HTTPException
from typing import Annotated
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, ValidationError

from driftguard_evals.memory.retrieval import EmbeddingError
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    SchemaVersion,
)


class OllamaEmbeddingSettings(DriftGuardModel):
    model: NonEmptyStr = "embeddinggemma"
    base_url: NonEmptyStr = "http://127.0.0.1:11434"
    timeout_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 30
    dimensions: SchemaVersion | None = None


_Component = Annotated[float, Field(strict=True, allow_inf_nan=False)]


class _OllamaEmbeddingResponse(BaseModel):
    embeddings: tuple[Annotated[tuple[_Component, ...], Field(min_length=1)]]


class OllamaEmbedder:
    def __init__(self, config: OllamaEmbeddingSettings | None = None) -> None:
        self.config = config if config is not None else OllamaEmbeddingSettings()

    def settings(self) -> Payload:
        return {
            "provider": "ollama",
            "truncate": False,
            **self.config.model_dump(mode="json"),
        }

    def embed(self, text: str) -> tuple[float, ...]:
        payload: Payload = {
            "model": self.config.model,
            "input": text,
            "truncate": False,
        }
        if self.config.dimensions is not None:
            payload["dimensions"] = self.config.dimensions

        try:
            request = Request(
                f"{self.config.base_url.rstrip('/')}/api/embed",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=self.config.timeout_seconds) as response:
                raw = response.read()
        except HTTPError as exc:
            exc.close()
            raise EmbeddingError(f"Ollama returned HTTP {exc.code}.") from exc
        except (OSError, ValueError, HTTPException) as exc:
            raise EmbeddingError(f"Ollama embedding request failed: {exc}") from exc

        try:
            (vector,) = _OllamaEmbeddingResponse.model_validate_json(raw).embeddings
        except ValidationError as exc:
            raise EmbeddingError("Invalid Ollama embedding response.") from exc
        if self.config.dimensions is not None and len(vector) != self.config.dimensions:
            raise EmbeddingError(
                "Ollama did not return the requested embedding dimensions."
            )
        return vector
