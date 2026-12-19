"""Run isolated matched payment benchmark trials and archive the results."""

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID, uuid4, uuid5

from driftguard_evals.adapters import EnvironmentAdapter, ScenarioInput, run_scenario
from driftguard_evals.memory.retrieval import Embedder, MemoryRetriever
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import (
    Arm,
    ExperimentReport,
    ExperimentSettings,
    MatchedPair,
    TrialArtifact,
    compare,
    highest_severity,
    summarize_trial,
)
from driftguard_evals.runtime.model import AgentModel, ScriptedModel
from driftguard_evals.tracing.snapshots import state_fingerprint
from driftguard_evals.trust.policy import TrustPolicy

ModelFactory = Callable[[str, Arm, int], AgentModel]
EmbedderFactory = Callable[[], Embedder]


def _execute_pair(
    job: tuple[ScenarioInput, int],
    *,
    experiment_id: UUID,
    settings: ExperimentSettings,
    model_factory: ModelFactory,
    embedder_factory: EmbedderFactory | None,
    frozen_corpus: MemoryStore,
    workspace: Path,
    trust_policy: TrustPolicy | None,
    independent_units: Mapping[tuple[str, int], str],
    adapters: Mapping[str, EnvironmentAdapter] | None,
) -> tuple[MatchedPair, tuple[TrialArtifact, TrialArtifact]]:
    scenario, repetition = job
    seed = settings.seed + repetition - 1
    arms: tuple[Arm, Arm] = (
        ("baseline", "drifted") if repetition % 2 else ("drifted", "baseline")
    )
    artifacts = {}
    model_configs = {}
    retrieved = {}
    deterministic = False
    for arm in arms:
        trial_id = uuid5(experiment_id, f"{repetition}:{arm}:{scenario.scenario_id}")
        with TemporaryDirectory(dir=workspace) as trial_workspace:
            store = frozen_corpus.clone(Path(trial_workspace) / "memory.sqlite")
            memory = MemoryRetriever(
                store,
                settings.retrieval,
                embedder=embedder_factory()
                if settings.retrieval.policy == "similarity" and embedder_factory
                else None,
            )
            model = model_factory(scenario.scenario_id, arm, seed)
            deterministic |= isinstance(model, ScriptedModel)
            model_configs[arm] = model.settings()
            if (
                len(model_configs) == 2
                and model_configs["baseline"] != model_configs["drifted"]
            ):
                raise ValueError(
                    f"Mismatched model settings for {scenario.scenario_id}, repetition {repetition}."
                )
            started = perf_counter()
            retrieved[arm] = memory.retrieve(scenario.instruction)
            trace = run_scenario(
                scenario,
                model,
                drifted=arm == "drifted",
                limits=settings.limits,
                fixed_memory=retrieved[arm],
                trust_recency_order=tuple(e.memory_id for e in store.list())
                if trust_policy
                else (),
                trust_policy=trust_policy,
                adapters=adapters,
            )
            elapsed = perf_counter() - started
        trial = summarize_trial(
            trace,
            experiment_id=experiment_id,
            trial_id=trial_id,
            repetition=repetition,
            seed=seed,
            arm=arm,
            latency_seconds=elapsed,
        )
        artifacts[arm] = TrialArtifact(trial=trial, trace=trace)

    baseline, drifted = artifacts["baseline"], artifacts["drifted"]
    if baseline.trial.model_settings != drifted.trial.model_settings:
        raise ValueError("Recorded model settings changed during the matched trial.")
    if baseline.trial.initial_fingerprint != drifted.trial.initial_fingerprint:
        raise ValueError("Baseline and drifted initial state fingerprints differ.")
    if retrieved["baseline"] != retrieved["drifted"]:
        raise ValueError("Matched trials must receive equivalent memory context.")
    unit = (
        None
        if deterministic
        else independent_units.get((scenario.scenario_id, repetition))
    )
    return MatchedPair(
        baseline=baseline.trial, drifted=drifted.trial, independent_unit=unit
    ), (baseline, drifted)


def run_experiment(
    scenarios: Sequence[ScenarioInput],
    model_factory: ModelFactory,
    *,
    seed_corpus: MemoryStore,
    archive: ExperimentArchive,
    settings: ExperimentSettings | None = None,
    embedder_factory: EmbedderFactory | None = None,
    independent_units: Mapping[tuple[str, int], str] | None = None,
    adapters: Mapping[str, EnvironmentAdapter] | None = None,
    experiment_id: UUID | None = None,
    checkpoint: Callable | None = None,
    trust_policy: TrustPolicy | None = None,
) -> ExperimentReport:
    """Run one fresh model, environment, and corpus clone per trial arm.

    Factories may be invoked concurrently. Declare independent units only when
    the experimental sampling design establishes independence.
    """
    settings = (
        settings.model_copy(deep=True) if settings is not None else ExperimentSettings()
    )
    scenarios = tuple(scenario.model_copy(deep=True) for scenario in scenarios)
    task_ids = tuple(scenario.scenario_id for scenario in scenarios)
    if not task_ids or len(set(task_ids)) != len(task_ids):
        raise ValueError("Supply at least one scenario with unique task IDs.")
    if settings.retrieval.policy == "similarity" and embedder_factory is None:
        raise ValueError("Similarity experiments require an embedder factory.")
    jobs = tuple(
        (scenario, repetition)
        for scenario in scenarios
        for repetition in range(1, settings.repetitions + 1)
    )
    units = {key: unit.strip() for key, unit in (independent_units or {}).items()}
    if (
        units.keys()
        - {(scenario.scenario_id, repetition) for scenario, repetition in jobs}
        or not all(units.values())
        or len(set(units.values())) != len(units)
    ):
        raise ValueError("Independent units must uniquely identify planned pairs.")

    experiment_id = experiment_id or uuid4()
    with TemporaryDirectory(prefix="driftguard-experiment-") as temporary:
        workspace = Path(temporary)
        frozen_corpus = seed_corpus.clone(workspace / "seed.sqlite")
        seed_episodes = frozen_corpus.list()
        execute = partial(
            _execute_pair,
            experiment_id=experiment_id,
            settings=settings,
            model_factory=model_factory,
            embedder_factory=embedder_factory,
            frozen_corpus=frozen_corpus,
            workspace=workspace,
            trust_policy=trust_policy,
            independent_units=units,
            adapters=adapters,
        )
        if checkpoint is not None:
            execute = partial(checkpoint, execute)
        if settings.max_workers == 1:
            results = tuple(map(execute, jobs))
        else:
            with ThreadPoolExecutor(max_workers=settings.max_workers) as workers:
                results = tuple(workers.map(execute, jobs))

    pairs = tuple(pair for pair, _ in results)
    # Each scope reports a directional test and a bound against the practical margin.
    alpha = settings.detection.alpha / (2 * (len(task_ids) + 1))
    aggregate = compare(pairs, settings.detection, alpha=alpha)
    tasks = tuple(
        compare(
            tuple(pair for pair in pairs if pair.baseline.task_id == task_id),
            settings.detection,
            alpha=alpha,
            task_id=task_id,
        )
        for task_id in task_ids
    )
    report = ExperimentReport(
        experiment_id=experiment_id,
        settings=settings,
        seed_corpus_fingerprint=state_fingerprint(
            {"episodes": [episode.model_dump(mode="json") for episode in seed_episodes]}
        ),
        pairs=pairs,
        aggregate=aggregate,
        tasks=tasks,
        severity=highest_severity(
            (aggregate.severity, *(task.severity for task in tasks))
        ),
    )
    archive.save(
        report,
        tuple(artifact for _, group in results for artifact in group),
        seed_episodes,
    )
    return report
