"""Resumable local orchestration over the existing experiment components."""

from collections.abc import Callable
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import TypeAdapter

from driftguard_evals.adapters import resolve_adapter
from driftguard_evals.diagnosis.engine import diagnose_trial
from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.experiments.config import AdapterRegistry, ResolvedManifest
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.experiments.reporting import RunSummary, summarize_run
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import MatchedPair, TrialArtifact
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.repair.engine import repair_memory
from driftguard_evals.repair.records import RepairCandidate, RepairEdit, RepairReport
from driftguard_evals.schemas import Payload
from driftguard_evals.tracing.snapshots import state_fingerprint
from driftguard_evals.trust.baselines import InterventionRuleBaseline, NeighborBaseline
from driftguard_evals.trust.dataset import dataset_from_reports
from driftguard_evals.trust.evaluation import PolicyEvaluation, compare_policies
from driftguard_evals.trust.policy import TrustPolicy, TrustSettings
from driftguard_evals.trust.records import TrustDataset, TrustPrediction
from driftguard_evals.trust.training import load_predictor

Stage = Literal["regress", "diagnose", "repair", "dataset", "baselines"]
_STAGES = ("regress", "diagnose", "repair", "dataset", "baselines")
_PAIR = TypeAdapter(tuple[MatchedPair, tuple[TrialArtifact, TrialArtifact]])


class _WithoutUtility:
    def __init__(self, predictor) -> None:
        self.predictor = predictor
        self.embedding_settings = predictor.embedding_settings
        self.identity = f"{predictor.identity}:without_utility"

    def predict(self, features) -> TrustPrediction | None:
        prediction = self.predictor.predict(features)
        return (
            prediction.model_copy(update={"utility": None})
            if prediction is not None
            else None
        )


def _factory(entries, name: str):
    if name not in entries:
        raise ValueError(f"Adapter {name!r} is not explicitly registered.")
    return entries[name]


def _digest(path: Path | None) -> str | None:
    if path is None:
        return None
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def run_workflow(
    manifest: ResolvedManifest,
    root: Path,
    adapters: AdapterRegistry,
    *,
    input_directory: Path = Path("."),
    until: Stage = "baselines",
) -> RunSummary:
    config = manifest.config
    cases = tuple(
        case for case in manifest.cases if case.source.partition == config.mode
    )
    scenarios = tuple(case.scenario for case in cases)
    all_adapters = {
        case.scenario.environment: resolve_adapter(
            case.scenario.environment, adapters.environments
        ).revision
        for case in manifest.cases
    }
    model_factory = _factory(adapters.models, config.model.name)
    embedder_factory = None
    if config.embedder is not None:
        build_embedding = _factory(adapters.embedders, config.embedder.name)
        embedder_factory = lambda: build_embedding(config.embedder.options)
    hypothesis_factory = None
    if config.hypothesis_model is not None:
        hypothesis_factory = _factory(adapters.models, config.hypothesis_model.name)
    checkpoint = input_directory / config.checkpoint if config.checkpoint else None
    baseline_data = (
        input_directory / config.baseline_dataset if config.baseline_dataset else None
    )
    if config.mode == "final" and checkpoint is not None and baseline_data is None:
        raise ValueError(
            "Locked checkpoint evaluation requires its training dataset for split verification."
        )
    primary_checkpoint = (
        input_directory / config.trust_checkpoint if config.trust_checkpoint else None
    )
    primary_trust = None
    if config.trust_mode == "rules":
        primary_trust = TrustPolicy(name="contract_rules")
    elif primary_checkpoint is not None:
        if not primary_checkpoint.is_file():
            raise FileNotFoundError(
                f"Experimental trust checkpoint missing: {primary_checkpoint}"
            )
        predictor = load_predictor(primary_checkpoint)
        if predictor is None:
            raise ValueError(
                "Experimental trust requires the optional PyTorch dependency."
            )
        primary_trust = TrustPolicy(
            predictor, embedder=embedder_factory() if embedder_factory else None
        )
    checkpoint_hash = _digest(checkpoint)
    data_hash = _digest(baseline_data)
    names = [f"model:{config.model.name}"]
    if config.embedder:
        names.append(f"embedder:{config.embedder.name}")
    if config.hypothesis_model:
        names.append(f"model:{config.hypothesis_model.name}")
    provider_revisions = {name: adapters.revisions.get(name, "1") for name in names}
    fingerprint = state_fingerprint(
        {
            "manifest": manifest.model_dump(mode="json"),
            "environment_revisions": all_adapters,
            "provider_revisions": provider_revisions,
            "checkpoint": checkpoint_hash,
            "trust_checkpoint": _digest(primary_checkpoint),
            "baseline_dataset": data_hash,
        }
    )
    run_id = config.run_id
    registry = WorkflowRegistry(root)
    stage_limit = _STAGES.index(until)
    experiment_id = uuid5(NAMESPACE_URL, f"driftguard:{run_id}:{fingerprint}")

    def make_model(seed: int):
        return model_factory(config.model.options, seed)

    def replay_factory(settings: Payload, seed: int):
        return make_model(seed)

    with (
        registry.session(run_id, fingerprint) as directory,
        TemporaryDirectory(prefix="driftguard-workflow-") as temporary,
    ):
        registry.step(
            run_id, "manifest", TypeAdapter(ResolvedManifest), lambda: manifest
        )
        registry.step(
            run_id,
            "inputs",
            TypeAdapter(Payload),
            lambda: {
                "fingerprint": fingerprint,
                "checkpoint": checkpoint_hash,
                "trust_checkpoint": _digest(primary_checkpoint),
                "baseline_dataset": data_hash,
                "environment_revisions": all_adapters,
                "provider_revisions": provider_revisions,
            },
        )
        archive = ExperimentArchive(directory / "archive")
        corpus = MemoryStore(Path(temporary) / "corpus.sqlite")
        for episode in reversed(config.memories):
            corpus.add(episode)

        def resume_pair(execute: Callable, job):
            scenario, repetition = job
            key = sha256(f"{scenario.scenario_id}:{repetition}".encode()).hexdigest()
            return registry.step(run_id, f"pair-{key}", _PAIR, lambda: execute(job))

        report = archive.recover(experiment_id)
        if report is None:
            report = run_experiment(
                scenarios,
                lambda task, arm, seed: make_model(seed),
                seed_corpus=corpus,
                archive=archive,
                settings=config.trials,
                embedder_factory=embedder_factory,
                adapters=adapters.environments,
                experiment_id=experiment_id,
                checkpoint=resume_pair,
                trust_policy=primary_trust,
                independent_units={
                    (item.task_id, item.repetition): item.unit
                    for item in config.independent_pairs
                },
            )

        diagnoses: tuple[DiagnosisReport, ...] = ()
        if stage_limit >= 1 and config.diagnosis is not None:
            failures = [
                pair.drifted
                for pair in report.pairs
                if pair.baseline.success and not pair.drifted.success
            ][: config.max_diagnoses]
            diagnoses = tuple(
                registry.step(
                    run_id,
                    f"diagnosis-{trial.trial_id}",
                    TypeAdapter(DiagnosisReport),
                    lambda trial=trial: diagnose_trial(
                        archive,
                        trial.trial_id,
                        replay_factory,
                        output_directory=directory / "diagnoses",
                        settings=config.diagnosis,
                        adapters=adapters.environments,
                        deterministic_model_key=f"script:{fingerprint}"
                        if config.model.name == "scripted"
                        else None,
                    ),
                )
                for trial in failures
            )

        repairs: tuple[RepairReport, ...] = ()
        if stage_limit >= 2 and config.repair is not None and diagnoses:
            related = tuple(
                case.scenario
                for case in manifest.cases
                if case.source.partition == "related"
            )
            held_out = tuple(
                case.scenario
                for case in manifest.cases
                if case.source.partition == "repair_holdout"
            )
            diagnosis = diagnoses[0]
            repairs = (
                registry.step(
                    run_id,
                    f"repair-{diagnosis.diagnosis_id}",
                    TypeAdapter(RepairReport),
                    lambda: repair_memory(
                        diagnosis,
                        archive,
                        replay_factory,
                        related=related,
                        held_out=held_out,
                        output_directory=directory / "repairs",
                        settings=config.repair,
                        hypothesis_model=hypothesis_factory(
                            config.hypothesis_model.options, config.trials.seed
                        )
                        if hypothesis_factory and config.hypothesis_model
                        else None,
                        adapters=adapters.environments,
                        embedder_factory=embedder_factory,
                    ),
                ),
            )

        dataset = None
        if stage_limit >= 3 and repairs:
            dataset = registry.step(
                run_id,
                "dataset",
                TypeAdapter(TrustDataset),
                lambda: dataset_from_reports(
                    zip(repairs, diagnoses, strict=True),
                    archive,
                    {
                        case.scenario.scenario_id: case.source.task_family
                        for case in manifest.cases
                    },
                    embedder=embedder_factory() if embedder_factory else None,
                    seed=config.trials.seed,
                ),
            )

        policies: dict[str, PolicyEvaluation] = {}
        if stage_limit >= 4 and config.baselines:

            def evaluate() -> dict[str, PolicyEvaluation]:
                learned = {}
                source_data = (
                    TrustDataset.model_validate_json(baseline_data.read_bytes())
                    if baseline_data
                    else dataset
                )
                if source_data is not None and config.mode in {"validation", "final"}:
                    families = {case.source.task_family for case in cases}
                    if any(
                        row.task_family in families
                        for row in (*source_data.train, *source_data.validation)
                    ):
                        raise ValueError(
                            "Evaluation task families overlap the model training or tuning dataset."
                        )
                if source_data is not None and source_data.train:
                    for name, predictor in {
                        "intervention_neighbors": NeighborBaseline(source_data.train),
                        "observational_utility": NeighborBaseline(
                            source_data.train, observational=True
                        ),
                        "counterfactual_rules": InterventionRuleBaseline(
                            source_data.train
                        ),
                    }.items():
                        learned[name] = TrustPolicy(
                            predictor,
                            embedder=embedder_factory() if embedder_factory else None,
                            name=name,
                        )
                if checkpoint is not None:
                    predictor = load_predictor(checkpoint)
                    if predictor is None:
                        raise ValueError(
                            "Checkpoint evaluation requires the optional PyTorch dependency."
                        )
                    if (
                        source_data is not None
                        and predictor.metadata.dataset_fingerprint
                        != state_fingerprint(source_data.model_dump(mode="json"))
                    ):
                        raise ValueError(
                            "Checkpoint and training dataset fingerprints disagree."
                        )
                    for name, configured, rules in (
                        ("learned_trust", predictor, True),
                        ("learned_without_rules", predictor, False),
                        (
                            "learned_without_utility_gate",
                            _WithoutUtility(predictor),
                            True,
                        ),
                    ):
                        learned[name] = TrustPolicy(
                            configured,
                            embedder=embedder_factory() if embedder_factory else None,
                            settings=TrustSettings(rules_enabled=rules),
                            name=name,
                        )
                accepted = next(
                    (
                        candidate
                        for repair in repairs
                        if repair.decision == "accepted"
                        for candidate in repair.candidates
                        if candidate.candidate_id == repair.selected_candidate_id
                    ),
                    None,
                )
                overlays = (
                    {"diagnosis_and_repair": accepted} if accepted is not None else {}
                )
                if diagnoses:
                    diagnosis = diagnoses[0]
                    evidence = next(
                        (
                            item
                            for item in diagnosis.ranked_interventions
                            if item.intervention.kind == "remove"
                            and item.effects.success_gain > 0
                        ),
                        None,
                    )
                    if evidence is not None:
                        source = archive.load_trace(diagnosis.original_trial_id)
                        if source is None or source.trace.memory_context is None:
                            raise ValueError(
                                "Diagnosis-only comparison is missing its original memory context."
                            )
                        targets = set(evidence.intervention.episode_ids)
                        overlays["diagnosis_only"] = RepairCandidate(
                            candidate_id=uuid5(
                                diagnosis.diagnosis_id, "diagnosis-only"
                            ),
                            edits=tuple(
                                RepairEdit(action="suppress", original=episode)
                                for episode in source.trace.memory_context.episodes
                                if episode.memory_id in targets
                            ),
                            source="diagnosis",
                        )
                return compare_policies(
                    scenarios,
                    corpus,
                    lambda task, seed: make_model(seed),
                    learned=learned,
                    embedder_factory=embedder_factory,
                    seed=config.trials.seed,
                    repetitions=config.trials.repetitions,
                    adapters=adapters.environments,
                    overlays=overlays,
                    limits=config.trials.limits,
                )

            policies = registry.step(
                run_id, "baselines", TypeAdapter(dict[str, PolicyEvaluation]), evaluate
            )

        return registry.step(
            run_id,
            f"summary-{until}",
            TypeAdapter(RunSummary),
            lambda: summarize_run(
                run_id,
                config.mode,
                report,
                archive,
                cases,
                diagnoses,
                repairs,
                policies,
                dataset_available=dataset is not None,
            ),
        )
