"""Validated local manifests and explicitly registered adapters."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from driftguard_evals.adapters import (
    PAYMENT_ADAPTER,
    EnvironmentAdapter,
    Scenario,
    scenario_case,
)
from driftguard_evals.benchmarks import PaymentBenchmarkScenario
from driftguard_evals.diagnosis.evidence import DiagnosisSettings
from driftguard_evals.environments.inventory import (
    InventoryEnvironment,
    InventoryEvaluator,
    InventoryProfile,
)
from driftguard_evals.memory.records import MemoryEpisode
from driftguard_evals.memory.retrieval import Embedder
from driftguard_evals.regression.reports import ExperimentSettings
from driftguard_evals.repair.records import RepairSettings
from driftguard_evals.runtime.model import (
    AgentModel,
    AssistantMessage,
    ModelError,
    ScriptedModel,
)
from driftguard_evals.runtime.ollama import OllamaModel, OllamaSettings
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload, ToolCall
from driftguard_evals.tracing.snapshots import state_fingerprint

Partition = Literal[
    "exploratory", "train", "validation", "final", "related", "repair_holdout"
]
Mode = Literal["exploratory", "train", "validation", "final"]


class AdapterSpec(DriftGuardModel):
    name: NonEmptyStr
    options: Payload = Field(default_factory=dict)


class CaseSpec(DriftGuardModel):
    path: NonEmptyStr
    task_family: NonEmptyStr
    drift_family: NonEmptyStr
    partition: Partition = "exploratory"
    unchanged: bool = False
    expected_regression: bool | None = None
    implicated_episode_ids: tuple[UUID, ...] = ()
    beneficial_episode_ids: tuple[UUID, ...] = ()


class IndependentPair(DriftGuardModel):
    task_id: NonEmptyStr
    repetition: Annotated[int, Field(strict=True, ge=1)]
    unit: NonEmptyStr


class ExperimentManifest(DriftGuardModel):
    manifest_version: Literal[1] = 1
    run_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")]
    mode: Mode = "exploratory"
    model: AdapterSpec
    embedder: AdapterSpec | None = None
    hypothesis_model: AdapterSpec | None = None
    cases: Annotated[tuple[CaseSpec, ...], Field(min_length=1)]
    memories: tuple[MemoryEpisode, ...] = ()
    independent_pairs: tuple[IndependentPair, ...] = ()
    trials: ExperimentSettings = Field(default_factory=ExperimentSettings)
    diagnosis: DiagnosisSettings | None = None
    repair: RepairSettings | None = None
    baselines: bool = False
    held_out_drift_families: bool = False
    trust_mode: Literal["rules", "off", "experimental"] = "rules"
    trust_checkpoint: NonEmptyStr | None = None
    checkpoint: NonEmptyStr | None = None
    baseline_dataset: NonEmptyStr | None = None
    max_diagnoses: Annotated[int, Field(strict=True, ge=1)] = 1

    @model_validator(mode="after")
    def validate_partitions(self) -> "ExperimentManifest":
        if (self.trust_mode == "experimental") != (self.trust_checkpoint is not None):
            raise ValueError(
                "Experimental trust mode requires an explicit trust_checkpoint."
            )
        if self.trust_mode == "experimental" and self.mode in {"validation", "final"}:
            raise ValueError(
                "Experimental primary trust is limited to development manifests."
            )
        if not any(case.partition == self.mode for case in self.cases):
            raise ValueError("No benchmark cases match the selected mode.")
        if self.repair is not None and (
            self.diagnosis is None
            or self.max_diagnoses != 1
            or not {"related", "repair_holdout"}
            <= {case.partition for case in self.cases}
        ):
            raise ValueError(
                "Repair requires one diagnosis and separate related and repair_holdout cases."
            )
        if self.mode in {"validation", "final"} and (
            self.repair is not None or self.diagnosis is not None
        ):
            raise ValueError(
                "Locked evaluation modes cannot generate or tune repairs or diagnoses."
            )
        if self.trials.retrieval.policy == "similarity" and self.embedder is None:
            raise ValueError("Similarity retrieval requires a registered embedder.")
        if len(
            {(item.task_id, item.repetition) for item in self.independent_pairs}
        ) != len(self.independent_pairs):
            raise ValueError(
                "Independent pairs must identify unique trial repetitions."
            )
        if len({episode.memory_id for episode in self.memories}) != len(self.memories):
            raise ValueError("Seed episode IDs must be unique.")
        reserved = {
            case.task_family for case in self.cases if case.partition == "final"
        }
        available = {
            case.task_family for case in self.cases if case.partition != "final"
        }
        if reserved & available:
            raise ValueError("Final task families overlap the development partitions.")
        if self.held_out_drift_families:
            final = {
                case.drift_family for case in self.cases if case.partition == "final"
            }
            other = {
                case.drift_family for case in self.cases if case.partition != "final"
            }
            if not final or final & other:
                raise ValueError(
                    "Held-out drift families must appear exclusively in the final partition."
                )
        return self


class ResolvedCase(DriftGuardModel):
    source: CaseSpec
    scenario: Scenario


class ResolvedManifest(DriftGuardModel):
    config: ExperimentManifest
    cases: tuple[ResolvedCase, ...]


@dataclass(frozen=True)
class AdapterRegistry:
    environments: Mapping[str, EnvironmentAdapter]
    models: Mapping[str, Callable[[Payload, int], AgentModel]]
    embedders: Mapping[str, Callable[[Payload], Embedder]]
    revisions: Mapping[str, str] = field(default_factory=dict)


def _read(path: Path):
    if path.suffix.lower() in {".yaml", ".yml"}:
        try:
            import yaml
        except ImportError as exc:
            raise ValueError(
                "YAML requires optional PyYAML. Supply JSON or install PyYAML later."
            ) from exc
        try:
            return yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML document in {path}.") from exc
    return json.loads(path.read_bytes())


def load_manifest(path: Path) -> ResolvedManifest:
    manifest = ExperimentManifest.model_validate(_read(path))
    cases = []
    for source in manifest.cases:
        target = path.parent / source.path
        content = _read(target)
        case = (
            Scenario.model_validate(content)
            if isinstance(content, dict)
            and ("environment" in content or "starting_state" in content)
            else scenario_case(PaymentBenchmarkScenario.model_validate(content))
        )
        if source.unchanged:
            case = case.model_copy(
                update={
                    "drifted_profile": case.baseline_profile,
                    "drifted_expected": case.baseline_expected,
                }
            )
        cases.append(ResolvedCase(source=source, scenario=case))
    if len({item.scenario.scenario_id for item in cases}) != len(cases):
        raise ValueError("Benchmark scenario IDs must be unique across partitions.")

    def input_key(item):
        return state_fingerprint(
            {
                "environment": item.scenario.environment,
                "instruction": item.scenario.instruction,
                "state": item.scenario.starting_state,
            }
        )

    final = {input_key(item) for item in cases if item.source.partition == "final"}
    if final & {input_key(item) for item in cases if item.source.partition != "final"}:
        raise ValueError("Final benchmark inputs overlap the development partitions.")
    return ResolvedManifest(config=manifest, cases=tuple(cases))


class _ScriptRule(DriftGuardModel):
    instruction: NonEmptyStr
    tool_contains: str = ""
    memory_contains: str = ""
    calls: tuple[ToolCall, ...] = ()


class _ScriptConfig(DriftGuardModel):
    rules: tuple[_ScriptRule, ...] = ()


class ManifestScript(ScriptedModel):
    """Explicitly scripted verification for manifests with synthetic fixtures."""

    def __init__(self, options: Payload, seed: int) -> None:
        super().__init__(())
        self.config = _ScriptConfig.model_validate(options)
        self.seed = seed
        self.identity = state_fingerprint(self.config.model_dump(mode="json"))

    def settings(self) -> Payload:
        return {"provider": "scripted", "seed": self.seed, "script": self.identity}

    def complete(self, messages, tools):
        if len(messages) > 2:
            return AssistantMessage(content="Scripted execution finished.")
        description = " ".join(tool.model_dump_json() for tool in tools)
        for rule in self.config.rules:
            if (
                rule.instruction == messages[1].content
                and rule.tool_contains in description
                and rule.memory_contains in messages[0].content
            ):
                return AssistantMessage(
                    content="" if rule.calls else "Scripted no-op.",
                    tool_calls=rule.calls,
                )
        raise ModelError(
            "invalid_model_response",
            "No scripted rule matches the supplied task and tools.",
        )


class TokenEmbedder:
    """Deterministic feature-hashing double. Use only for engineering verification."""

    def __init__(self, options: Payload) -> None:
        if options:
            raise ValueError("The token test embedder does not accept options.")

    def settings(self) -> Payload:
        return {"provider": "token_fixture", "revision": 1}

    def embed(self, text: str) -> tuple[float, ...]:
        vectors = [0.0] * 32
        for token in re.findall(r"\w+", text.casefold()) or ["empty"]:
            vectors[
                int(state_fingerprint({"token": token})[:8], 16) % len(vectors)
            ] += 1
        return tuple(vectors)


def _inventory(state: Payload, profile: Payload) -> InventoryEnvironment:
    return InventoryEnvironment(
        state["stock"], InventoryProfile.model_validate(profile)
    )


def _ollama(options: Payload, seed: int) -> OllamaModel:
    return OllamaModel(OllamaSettings.model_validate({**options, "seed": seed}))


def _embed(options: Payload) -> Embedder:
    from driftguard_evals.memory.ollama import OllamaEmbedder, OllamaEmbeddingSettings

    return OllamaEmbedder(OllamaEmbeddingSettings.model_validate(options))


def builtin_registry() -> AdapterRegistry:
    inventory = EnvironmentAdapter("inventory", "1", _inventory, InventoryEvaluator)
    return AdapterRegistry(
        environments={PAYMENT_ADAPTER.name: PAYMENT_ADAPTER, inventory.name: inventory},
        models={"scripted": ManifestScript, "ollama": _ollama},
        embedders={"token_fixture": TokenEmbedder, "ollama": _embed},
    )
