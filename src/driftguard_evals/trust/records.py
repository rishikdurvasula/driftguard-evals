"""Versioned feature, supervision, and inference records."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload

TrustAction = Literal["reuse", "revalidate", "suppress"]
ACTIONS: tuple[TrustAction, ...] = ("reuse", "revalidate", "suppress")
Split = Literal["train", "validation", "test"]
Bounded = Annotated[float, Field(ge=-1, le=1)]
Probability = Annotated[float, Field(ge=0, le=1)]


class TrustFeatures(DriftGuardModel):
    similarity: Bounded | None = None
    recency: Probability | None = None
    context_position: Probability
    curated: bool
    version_match: bool | None = None
    contract: Literal["compatible", "contradiction", "unknown"]

    def vector(self) -> tuple[float, ...]:
        return (
            self.similarity if self.similarity is not None else 0.0,
            float(self.similarity is not None),
            self.recency if self.recency is not None else 0.0,
            float(self.recency is not None),
            self.context_position,
            float(self.curated),
            float(self.version_match is True),
            float(self.version_match is not None),
            float(self.contract == "compatible"),
            float(self.contract == "contradiction"),
        )


class TrustPrediction(DriftGuardModel):
    utility: Bounded | None = None
    probabilities: tuple[Probability, Probability, Probability] | None = None

    @model_validator(mode="after")
    def validate_probabilities(self) -> "TrustPrediction":
        if self.probabilities is not None and abs(sum(self.probabilities) - 1) > 1e-5:
            raise ValueError("Action probabilities must sum to one.")
        return self

    @property
    def action(self) -> TrustAction | None:
        if self.probabilities is None:
            return None
        return ACTIONS[max(range(len(ACTIONS)), key=self.probabilities.__getitem__)]


class TrustDecision(DriftGuardModel):
    episode_id: UUID
    features: TrustFeatures
    prediction: TrustPrediction | None
    action: TrustAction
    included: bool
    reason: NonEmptyStr


class TrustTrace(DriftGuardModel):
    policy: NonEmptyStr
    settings: Payload
    decisions: tuple[TrustDecision, ...]


class EvidenceProvenance(DriftGuardModel):
    diagnosis_id: UUID
    control_id: UUID
    intervention_id: UUID
    task_id: NonEmptyStr
    stage: NonEmptyStr
    action: NonEmptyStr
    episode_ids: tuple[UUID, ...]
    control_success: bool | None
    intervention_success: bool | None
    independent_unit: NonEmptyStr | None
    usable: bool
    reason: NonEmptyStr


class TrustExample(DriftGuardModel):
    group: NonEmptyStr
    task_family: NonEmptyStr
    episode_id: UUID
    features: TrustFeatures
    utility: Bounded | None = None
    action: TrustAction | None = None
    weight: Probability
    observed_success: Probability | None = None
    independent_pairs: int = 0
    utility_interval: tuple[Bounded, Bounded] | None = None
    evidence: tuple[EvidenceProvenance, ...]


class TrustDataset(DriftGuardModel):
    dataset_version: Literal[1] = 1
    feature_version: Literal[1] = 1
    split_seed: int
    embedding_settings: Payload | None
    train: tuple[TrustExample, ...]
    validation: tuple[TrustExample, ...]
    test: tuple[TrustExample, ...]
    audit: tuple[EvidenceProvenance, ...]
