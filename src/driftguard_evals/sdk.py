"""Public functional entry points for local, isolated agent experiments."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from driftguard_evals.adapters import EnvironmentAdapter, Scenario, run_scenario
from driftguard_evals.callable_suite import (
    Case,
    Report,
    Result,
    Suite,
    Verdict,
    baseline,
    test,
)
from driftguard_evals.diagnosis.engine import diagnose_trial, diagnosis_blocker
from driftguard_evals.environments.base import BaseEnvironment, ToolHandler
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.experiments.config import (
    AdapterRegistry,
    builtin_registry,
    load_manifest,
)
from driftguard_evals.experiments.datasets import assemble_dataset
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.experiments.reporting import RunSummary
from driftguard_evals.experiments.workflow import Stage, run_workflow
from driftguard_evals.memory.retrieval import Embedder, MemoryRetriever
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.observations import Operation
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.evidence import (
    InvariantResult,
    archived_evidence,
    compare_execution_evidence,
)
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.repair.engine import repair_memory
from driftguard_evals.repair.overlay import OverlayJournal, apply_overlay
from driftguard_evals.runtime.agent import run_agent
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.schemas import Payload, ToolDefinition
from driftguard_evals.tracing.inspection import diff_traces, playback
from driftguard_evals.tracing.portable import Trace, load_trace, write_trace
from driftguard_evals.tracing.recording import observe, project_trace
from driftguard_evals.tracing.snapshots import SnapshotManager
from driftguard_evals.trust.dataset import dataset_from_reports
from driftguard_evals.trust.evaluation import compare_policies
from driftguard_evals.trust.policy import TrustPolicy
from driftguard_evals.trust.training import load_predictor, train_trust_policy

__all__ = [
    "AdapterRegistry",
    "AgentModel",
    "BaseEnvironment",
    "BaseEvaluator",
    "Case",
    "EnvironmentAdapter",
    "ExperimentArchive",
    "InvariantResult",
    "MemoryRetriever",
    "MemoryStore",
    "Operation",
    "OverlayJournal",
    "Report",
    "Result",
    "Scenario",
    "SnapshotManager",
    "Suite",
    "Trace",
    "TrustPolicy",
    "Verdict",
    "activate_repair",
    "apply_overlay",
    "archived_evidence",
    "assemble_dataset",
    "baseline",
    "builtin_registry",
    "compare_execution_evidence",
    "compare_policies",
    "dataset_from_reports",
    "deactivate_repair",
    "diagnose_trial",
    "diagnosis_blocker",
    "diff_traces",
    "export_report",
    "load_manifest",
    "load_predictor",
    "load_trace",
    "observe",
    "playback",
    "project_trace",
    "register_embedder",
    "register_environment",
    "register_model",
    "register_tool",
    "repair_memory",
    "rollback_repair",
    "run_agent",
    "run_experiment",
    "run_scenario",
    "run_workflow",
    "test",
    "train_trust_policy",
    "write_trace",
]


def _register(entries, name, value):
    if not name or name in entries:
        raise ValueError(f"Empty or duplicate registration name: {name!r}")
    return {**entries, name: value}


def register_environment(
    registry: AdapterRegistry, adapter: EnvironmentAdapter
) -> AdapterRegistry:
    return replace(
        registry, environments=_register(registry.environments, adapter.name, adapter)
    )


def register_model(
    registry: AdapterRegistry,
    name: str,
    factory: Callable[[Payload, int], AgentModel],
    *,
    revision: str = "1",
) -> AdapterRegistry:
    return replace(
        registry,
        models=_register(registry.models, name, factory),
        revisions={**registry.revisions, f"model:{name}": revision},
    )


def register_embedder(
    registry: AdapterRegistry,
    name: str,
    factory: Callable[[Payload], Embedder],
    *,
    revision: str = "1",
) -> AdapterRegistry:
    return replace(
        registry,
        embedders=_register(registry.embedders, name, factory),
        revisions={**registry.revisions, f"embedder:{name}": revision},
    )


def register_tool(
    tools: Mapping[str, tuple[ToolDefinition, ToolHandler]],
    definition: ToolDefinition,
    handler: ToolHandler,
) -> dict[str, tuple[ToolDefinition, ToolHandler]]:
    return _register(tools, definition.name, (definition, handler))


def activate_repair(journal: OverlayJournal, report):
    return journal.activate(report)


def deactivate_repair(journal: OverlayJournal) -> None:
    journal.deactivate()


def rollback_repair(journal: OverlayJournal):
    return journal.rollback()


def export_report(root: Path, run_id: str, *, stage: Stage = "baselines") -> RunSummary:
    # The path is user input even when exporting a completed run.
    from re import fullmatch

    if not fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
        raise ValueError("Invalid run ID.")
    if stage not in {"regress", "diagnose", "repair", "dataset", "baselines"}:
        raise ValueError("Invalid report stage.")
    result = WorkflowRegistry(root).read_step(run_id, f"summary-{stage}")
    if result is None:
        raise ValueError(f"Run {run_id!r} has no report for stage {stage!r}.")
    return RunSummary.model_validate_json(result[0])
