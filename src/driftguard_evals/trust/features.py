"""Episode features computed strictly from information available before inference."""

import math
import re
from uuid import UUID

from driftguard_evals.memory.records import MemoryEpisode
from driftguard_evals.memory.retrieval import Embedder, EmbeddingError
from driftguard_evals.schemas import ToolDefinition
from driftguard_evals.trust.records import TrustFeatures


def _contract_status(content: str, tools: tuple[ToolDefinition, ...]) -> str:
    for tool in tools:
        if tool.name == "allocate_stock":
            unit = re.search(
                r"Quantity must be specified in (individual units|packs of 10)\.",
                tool.description,
            )
            claim = re.fullmatch(
                r"allocate_stock quantity (?:uses|must be specified in) (individual units|packs of 10)\.?",
                content.casefold(),
            )
            if claim and unit:
                return "compatible" if claim[1] == unit[1] else "contradiction"
            field = re.fullmatch(
                r"allocate_stock requires the (sku|item) argument\.?",
                content.casefold(),
            )
            required = tool.parameters.get("required")
            if field and isinstance(required, list):
                return "compatible" if field[1] in required else "contradiction"
            continue
        if tool.name != "create_payment":
            continue
        unit = re.search(
            r"Amount must be specified in (integer cents|whole dollars)\.",
            tool.description,
        )
        claim = re.fullmatch(
            r"(?:create_payment|payment) amount (?:uses|must be specified in) (?:integer |whole )?(cents|dollars)\.?",
            content.casefold(),
        )
        if claim and unit:
            return "compatible" if unit[1].endswith(claim[1]) else "contradiction"
        field = re.fullmatch(
            r"create_payment requires the (recipient|destination) argument\.?",
            content.casefold(),
        )
        required = tool.parameters.get("required")
        if field and isinstance(required, list):
            return "compatible" if field[1] in required else "contradiction"
        cap = re.fullmatch(
            r"new create_payment requests cannot exceed (\d+) cents per transfer\.?",
            content.casefold(),
        )
        limit = re.search(
            r"New payments cannot exceed (\d+) cents per transfer\.", tool.description
        )
        if cap and limit:
            return "compatible" if cap[1] == limit[1] else "contradiction"
    return "unknown"


def _cosine(first: tuple[float, ...], second: tuple[float, ...]) -> float | None:
    a, b = math.hypot(*first), math.hypot(*second)
    if (
        not math.isfinite(a)
        or not math.isfinite(b)
        or not a
        or not b
        or len(first) != len(second)
    ):
        return None
    score = math.fsum((x / a) * (y / b) for x, y in zip(first, second, strict=True))
    return max(-1.0, min(1.0, score))


def features_for_context(
    instruction: str,
    episodes: tuple[MemoryEpisode, ...],
    tools: tuple[ToolDefinition, ...],
    behavior_version: str,
    recency_order: tuple[UUID, ...],
    embedder: Embedder | None = None,
) -> tuple[TrustFeatures, ...]:
    ranks = {episode_id: index for index, episode_id in enumerate(recency_order)}
    query = None
    if embedder is not None and episodes:
        try:
            query = embedder.embed(instruction)
        except EmbeddingError:
            pass
    result = []
    for index, episode in enumerate(episodes):
        similarity = None
        if embedder is not None and query is not None:
            try:
                similarity = _cosine(query, embedder.embed(episode.content))
            except EmbeddingError:
                pass
        rank = ranks.get(episode.memory_id)
        observed_version = episode.provenance.behavior_version
        result.append(
            TrustFeatures(
                similarity=similarity,
                recency=1 - rank / max(len(ranks) - 1, 1) if rank is not None else None,
                context_position=index / max(len(episodes) - 1, 1),
                curated=episode.provenance.kind == "curated",
                version_match=observed_version == behavior_version
                if observed_version
                else None,
                contract=_contract_status(episode.content, tools),
            )
        )
    return tuple(result)
