"""Collect training evidence from several isolated workflow runs."""

import re
from collections.abc import Iterable
from pathlib import Path

from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.experiments.config import ResolvedManifest
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.memory.retrieval import Embedder
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.repair.records import RepairReport
from driftguard_evals.trust.dataset import dataset_from_reports
from driftguard_evals.trust.records import TrustDataset


def assemble_dataset(
    root: Path,
    run_ids: Iterable[str],
    *,
    embedder: Embedder | None = None,
    seed: int = 42,
) -> TrustDataset:
    registry = WorkflowRegistry(root)
    families = {}
    pairs = []
    archives = {}
    for run_id in dict.fromkeys(run_ids):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", run_id):
            raise ValueError("Invalid source run ID.")
        saved = registry.read_step(run_id, "manifest")
        if saved is None:
            raise ValueError(f"No resolved manifest exists for {run_id!r}.")
        manifest = ResolvedManifest.model_validate_json(saved[0])
        if manifest.config.mode in {"validation", "final"}:
            raise ValueError("Locked evaluation runs cannot be dataset sources.")
        for case in manifest.cases:
            task, family = case.scenario.scenario_id, case.source.task_family
            if families.setdefault(task, family) != family:
                raise ValueError(
                    f"Task {task!r} has inconsistent family identifiers across runs."
                )
        diagnoses = {}
        repairs = []
        for name in registry.completed_steps(run_id):
            if name.startswith("diagnosis-"):
                record = DiagnosisReport.model_validate_json(
                    registry.read_step(run_id, name)[0]
                )
                diagnoses[record.diagnosis_id] = record
            elif name.startswith("repair-"):
                repairs.append(
                    RepairReport.model_validate_json(
                        registry.read_step(run_id, name)[0]
                    )
                )
        if not repairs:
            raise ValueError(f"Run {run_id!r} has no published repair evidence.")
        archive = ExperimentArchive(root / run_id / "archive")
        for repair in repairs:
            if repair.diagnosis_id not in diagnoses:
                raise ValueError("Repair evidence has no matching diagnosis.")
            pairs.append((repair, diagnoses[repair.diagnosis_id]))
            archives[repair.experiment_id] = archive
    if not pairs:
        raise ValueError("Supply at least one published research run.")
    return dataset_from_reports(
        pairs, archives.__getitem__, families, embedder=embedder, seed=seed
    )
