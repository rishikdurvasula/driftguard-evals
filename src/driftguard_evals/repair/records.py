"""Versioned repair configuration, decisions, and training evidence."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from driftguard_evals.diagnosis.evidence import ReplayMetrics
from driftguard_evals.memory.records import MemoryEpisode
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.schemas import (
    DriftGuardModel,
    NonEmptyStr,
    Payload,
    SchemaVersion,
)

Rate = Annotated[float, Field(ge=0, le=1)]
Cost = Annotated[float, Field(ge=0, allow_inf_nan=False)]
RepairAction = Literal["suppress", "replace", "revalidate"]
SelectionAction = Literal[
    "pilot", "extend", "eliminate", "budget_skip", "select", "held_out"
]


class RepairEdit(DriftGuardModel):
    action: RepairAction
    original: MemoryEpisode
    replacement: MemoryEpisode | None = None
    behavior_version: NonEmptyStr | None = None

    @model_validator(mode="after")
    def validate_edit(self) -> "RepairEdit":
        if self.action == "suppress":
            if self.replacement is not None:
                raise ValueError("Suppression cannot include a replacement.")
        elif self.replacement is None or self.behavior_version is None:
            raise ValueError(
                "Replacement and revalidation require a record and behavior scope."
            )
        elif self.replacement.memory_id != self.original.memory_id:
            raise ValueError("Overlay edits must retain the original memory ID.")
        elif (
            self.action == "revalidate"
            and self.replacement.content != self.original.content
        ):
            raise ValueError("Revalidation cannot change memory content.")
        return self


class RepairCandidate(DriftGuardModel):
    candidate_id: UUID
    edits: Annotated[tuple[RepairEdit, ...], Field(min_length=1)]
    source: Literal["diagnosis", "rule", "model"]
    diagnosis_ranks: tuple[SchemaVersion, ...] = ()
    fact_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def unique_targets(self) -> "RepairCandidate":
        if len({edit.original.memory_id for edit in self.edits}) != len(self.edits):
            raise ValueError("A repair cannot edit the same episode twice.")
        return self


class RepairSettings(DriftGuardModel):
    max_candidates: SchemaVersion = 8
    max_replays: Annotated[int, Field(strict=True, ge=2)] = 48
    max_screen_rounds: SchemaVersion = 2
    held_out_rounds: SchemaVersion = 1
    min_recovery_gain: Annotated[float, Field(gt=0, le=1)] = 0.5
    max_new_failures: Annotated[int, Field(strict=True, ge=0)] = 0
    max_operational_increase: Rate = 0
    max_added_tool_calls: Cost = 1
    max_added_latency_seconds: Cost | None = None
    min_held_out_exposures: SchemaVersion = 1
    min_held_out_control_successes: SchemaVersion = 1


class ValidationPair(DriftGuardModel):
    pair_id: UUID
    candidate_id: UUID
    stage: Literal["original", "related", "held_out"]
    task_id: NonEmptyStr
    seed: int
    control: ExecutionTrace
    repaired: ExecutionTrace
    control_metrics: ReplayMetrics
    repaired_metrics: ReplayMetrics
    context_changed: bool


class ValidationSummary(DriftGuardModel):
    pairs: int
    control_successes: int
    repaired_successes: int
    recovered_tasks: int
    newly_failed_tasks: int
    operational_failure_increase: float
    mean_added_tool_calls: float
    mean_added_latency_seconds: float
    context_exposures: int
    exposed_control_successes: int


class SelectionDecision(DriftGuardModel):
    candidate_id: UUID
    action: SelectionAction
    reason: NonEmptyStr


class RepairReport(DriftGuardModel):
    report_version: Literal[1] = 1
    repair_id: UUID
    diagnosis_id: UUID
    original_trial_id: UUID
    experiment_id: UUID
    seed_corpus_fingerprint: NonEmptyStr
    hypothesis_model_settings: Payload | None = None
    settings: RepairSettings
    candidates: tuple[RepairCandidate, ...]
    rejected_hypotheses: tuple[str, ...]
    selection: tuple[SelectionDecision, ...]
    validation: tuple[ValidationPair, ...]
    selected_candidate_id: UUID | None = None
    related_task_ids: tuple[NonEmptyStr, ...]
    held_out_task_ids: tuple[NonEmptyStr, ...]
    original_summary: ValidationSummary | None = None
    related_summary: ValidationSummary | None = None
    held_out_summary: ValidationSummary | None = None
    decision: Literal["accepted", "rejected", "deferred"]
    reasons: tuple[NonEmptyStr, ...]


class TrainingEvidence(DriftGuardModel):
    evidence_version: Literal[1] = 1
    repair_id: UUID
    diagnosis_id: UUID
    experiment_id: UUID
    original_trial_id: UUID
    task_id: NonEmptyStr
    behavior_version: NonEmptyStr
    stage: Literal["diagnosis", "original", "related", "held_out"]
    partition: Literal["exploratory", "evaluation_only"]
    action: NonEmptyStr
    episode_ids: tuple[UUID, ...]
    candidate_id: UUID | None = None
    validation_pair_id: UUID | None = None
    control_trace_id: UUID
    intervention_trace_id: UUID
    control: ReplayMetrics
    intervention: ReplayMetrics
    repair_decision: Literal["accepted", "rejected", "deferred"] | None = None
    independent_unit: NonEmptyStr | None = None
    cache_hit: bool = False
    context_changed: bool
    control_reproduced_original: bool | None = None
