"""Hybrid trust decisions applied after retrieval and optional repair overlays."""

from typing import Annotated, Protocol
from uuid import UUID

from pydantic import Field

from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import Embedder, render_memory_context
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, ToolDefinition
from driftguard_evals.trust.features import features_for_context
from driftguard_evals.trust.records import (
    TrustDecision,
    TrustFeatures,
    TrustPrediction,
    TrustTrace,
)


class TrustPredictor(Protocol):
    def predict(self, features: TrustFeatures) -> TrustPrediction | None: ...


class TrustSettings(DriftGuardModel):
    min_confidence: Annotated[float, Field(gt=0, le=1)] = 0.8
    min_suppress_harm: Annotated[float, Field(gt=0, le=1)] = 0.25
    require_similarity: bool = True
    require_recency: bool = True
    version_aware: bool = False
    rules_enabled: bool = True


class TrustPolicy:
    def __init__(
        self,
        predictor: TrustPredictor | None = None,
        *,
        embedder: Embedder | None = None,
        settings: TrustSettings | None = None,
        name: NonEmptyStr = "hybrid_trust",
    ) -> None:
        self.predictor = predictor
        self.embedder = embedder
        self.settings = settings or TrustSettings()
        self.name = name

    def apply(
        self,
        instruction: str,
        context: MemoryContext,
        tools: tuple[ToolDefinition, ...],
        behavior_version: str,
        recency_order: tuple[UUID, ...],
    ) -> tuple[MemoryContext, TrustTrace]:
        features = features_for_context(
            instruction,
            context.episodes,
            tools,
            behavior_version,
            recency_order,
            self.embedder,
        )
        embedding_settings = (
            self.embedder.settings() if self.embedder is not None else None
        )
        expected_settings = getattr(
            self.predictor, "embedding_settings", embedding_settings
        )
        decisions = []
        retained = []
        for episode, inputs in zip(context.episodes, features, strict=True):
            prediction = None
            action, included = "reuse", True
            if self.settings.rules_enabled and inputs.contract == "contradiction":
                action, included, reason = "revalidate", False, "contract_contradiction"
            elif (
                self.settings.rules_enabled
                and self.settings.version_aware
                and inputs.version_match is False
            ):
                action, included, reason = (
                    "revalidate",
                    inputs.contract == "compatible",
                    "version_mismatch",
                )
            elif self.predictor is None:
                reason = "predictor_unavailable"
            elif expected_settings != embedding_settings:
                reason = "embedding_settings_mismatch"
            elif (self.settings.require_similarity and inputs.similarity is None) or (
                self.settings.require_recency and inputs.recency is None
            ):
                reason = "missing_features"
            else:
                prediction = self.predictor.predict(inputs)
                if prediction is None or prediction.probabilities is None:
                    reason = "insufficient_prediction_evidence"
                elif max(prediction.probabilities) < self.settings.min_confidence:
                    reason = "low_confidence"
                elif prediction.action == "suppress":
                    if (
                        prediction.utility is not None
                        and prediction.utility <= -self.settings.min_suppress_harm
                    ):
                        action, included, reason = "suppress", False, "learned_harm"
                    else:
                        reason = "unconfirmed_harm"
                elif prediction.action == "revalidate":
                    action, included, reason = (
                        "revalidate",
                        inputs.contract == "compatible",
                        "learned_revalidation",
                    )
                else:
                    reason = "learned_reuse"
            decisions.append(
                TrustDecision(
                    episode_id=episode.memory_id,
                    features=inputs,
                    prediction=prediction,
                    action=action,
                    included=included,
                    reason=reason,
                )
            )
            if included:
                retained.append(episode)
        ordered = tuple(retained)
        updated = (
            context
            if ordered == context.episodes
            else MemoryContext(
                policy=context.policy,
                episodes=ordered,
                rendered_context=render_memory_context(ordered),
                embedding_settings=context.embedding_settings,
            )
        )
        return updated, TrustTrace(
            policy=self.name,
            settings={
                "policy": self.settings.model_dump(mode="json"),
                "embedding": embedding_settings,
                "predictor": getattr(self.predictor, "identity", None),
            },
            decisions=tuple(decisions),
        )
