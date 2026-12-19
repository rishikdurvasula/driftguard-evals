import json
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import DetectionSettings, ExperimentSettings
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel

MANIFESTS = Path(__file__).resolve().parents[2] / "benchmarks"
SEMANTIC = load_payment_benchmark(MANIFESTS / "semantic.json")
SCHEMA = load_payment_benchmark(MANIFESTS / "schema.json")
SCENARIOS = {scenario.scenario_id: scenario for scenario in (SEMANTIC, SCHEMA)}


class FakeEmbedder:
    def settings(self):
        return {"provider": "test", "model": "fixed"}

    def embed(self, text):
        return (1.0, 0.5)


def scripted(task_id, arm, seed):
    call = SCENARIOS[task_id].baseline.steps[0].call
    return ScriptedModel(
        (AssistantMessage(tool_calls=(call,)), AssistantMessage(content="Done."))
    )


@pytest.mark.parametrize("policy", ["memoryless", "recency", "similarity"])
def test_regression_metrics_and_archive_links(tmp_path, policy):
    seed = MemoryStore(tmp_path / "seed.sqlite")
    episode = MemoryEpisode(
        content="Past payment requests used cents.",
        provenance=MemoryProvenance(kind="curated", source="fixture"),
    )
    seed.add(episode)
    archive = ExperimentArchive(tmp_path / "results")
    settings = ExperimentSettings(
        repetitions=2,
        retrieval=RetrievalSettings(policy=policy),
        detection=DetectionSettings(min_independent_pairs=1),
    )
    report = run_experiment(
        [SEMANTIC, SCHEMA],
        scripted,
        seed_corpus=seed,
        archive=archive,
        settings=settings,
        embedder_factory=FakeEmbedder,
        independent_units={(task_id, 1): task_id for task_id in SCENARIOS},
    )
    assert report.severity == "critical"
    assert report.aggregate.baseline.task_success_rate == 1
    assert report.aggregate.drifted.task_success_rate == 0
    assert report.aggregate.drifted.tool_failure_rate == 0.5
    assert report.aggregate.drifted.semantic_failure_rate == 0.5
    assert report.aggregate.drifted.mean_tool_calls == 1
    assert report.aggregate.drifted.runtime_failure_rate == 0
    assert report.aggregate.evidence.independent_pairs == 0
    assert report.aggregate.evidence.p_value is None
    assert report.tasks[0].drifted.semantic_failure_rate == 1
    assert report.tasks[1].drifted.tool_failure_rate == 1
    assert report.tasks[1].drifted.semantic_failure_rate == 0
    assert archive.get_report(report.experiment_id) == report
    assert archive.search(task_id="schema", policy=policy, severity="critical") == (
        report,
    )
    assert not archive.search(task_id="unknown")
    assert archive.load_trace(uuid4()) is None
    corpus_path = archive.directory / str(report.experiment_id) / "seed-corpus.json"
    assert json.loads(corpus_path.read_text())["episodes"] == [
        episode.model_dump(mode="json")
    ]
    for pair in report.pairs:
        assert pair.baseline.seed == pair.drifted.seed == 41 + pair.baseline.repetition
        assert pair.baseline.model_settings == pair.drifted.model_settings
        assert pair.baseline.initial_fingerprint == pair.drifted.initial_fingerprint
        assert pair.independent_unit is None
        for trial in (pair.baseline, pair.drifted):
            artifact = archive.load_trace(trial.trial_id)
            assert artifact.trial == trial
            assert trial.retrieved_memory_ids == (
                () if policy == "memoryless" else (episode.memory_id,)
            )
            assert artifact.trace.task.task_id == trial.task_id
            assert artifact.trace.outcome.success == trial.success
            assert (archive.directory / trial.trace_path).is_file()
            prompt = " ".join(
                message.content for message in artifact.trace.messages[:2]
            )
            assert "expected_state" not in prompt and "2500" not in prompt
    assert seed.list() == (episode,)


def test_concurrency_preserves_order_initial_state_and_descriptive_results(tmp_path):
    seed = MemoryStore(tmp_path / "seed.sqlite")
    archive = ExperimentArchive(tmp_path / "results")
    gate = Barrier(2)

    def concurrent_factory(task_id, arm, seed):
        gate.wait(timeout=5)
        return scripted(task_id, arm, seed)

    sequential = run_experiment(
        [SEMANTIC],
        scripted,
        seed_corpus=seed,
        archive=archive,
        settings=ExperimentSettings(repetitions=2),
    )
    concurrent = run_experiment(
        [SEMANTIC],
        concurrent_factory,
        seed_corpus=seed,
        archive=archive,
        settings=ExperimentSettings(repetitions=2, max_workers=2),
    )
    assert [pair.baseline.repetition for pair in concurrent.pairs] == [1, 2]
    assert sequential.seed_corpus_fingerprint == concurrent.seed_corpus_fingerprint
    assert (
        len(
            {
                trial.trial_id
                for pair in concurrent.pairs
                for trial in (pair.baseline, pair.drifted)
            }
        )
        == 4
    )
    for old_pair, new_pair in zip(sequential.pairs, concurrent.pairs, strict=True):
        for old, new in (
            (old_pair.baseline, new_pair.baseline),
            (old_pair.drifted, new_pair.drifted),
        ):
            old_trace = archive.load_trace(old.trial_id).trace
            new_trace = archive.load_trace(new.trial_id).trace
            assert old_trace.messages == new_trace.messages
            assert old_trace.outcome == new_trace.outcome
            assert old_trace.initial_snapshot.state == new_trace.initial_snapshot.state
            assert new_trace.initial_snapshot.state["transactions"] == {}
            assert list(new_trace.final_snapshot.state["transactions"]) == [
                "txn_000001"
            ]


def test_incompatible_trial_config_does_not_publish_artifacts(tmp_path):
    archive = ExperimentArchive(tmp_path / "results")
    corpus = MemoryStore(tmp_path / "seed.sqlite")

    class MismatchedModel(ScriptedModel):
        def settings(self):
            return {"provider": "scripted", "changed": True}

    def factory(task_id, arm, seed):
        return MismatchedModel(()) if arm == "drifted" else scripted(task_id, arm, seed)

    with pytest.raises(ValueError, match="Mismatched model settings"):
        run_experiment([SEMANTIC], factory, seed_corpus=corpus, archive=archive)
    assert archive.search() == ()
    assert list(archive.directory.iterdir()) == [archive.directory / "index.sqlite"]


def test_corrected_script_produces_no_practical_regression(tmp_path):
    def corrected(task_id, arm, seed):
        run = SEMANTIC.corrected if arm == "drifted" else SEMANTIC.baseline
        return ScriptedModel(
            (
                AssistantMessage(tool_calls=tuple(step.call for step in run.steps)),
                AssistantMessage(content="Done."),
            )
        )

    report = run_experiment(
        [SEMANTIC],
        corrected,
        seed_corpus=MemoryStore(tmp_path / "seed.sqlite"),
        archive=ExperimentArchive(tmp_path / "results"),
        settings=ExperimentSettings(detection=DetectionSettings(thresholds={})),
    )
    assert (
        report.aggregate.baseline.task_success_rate
        == report.aggregate.drifted.task_success_rate
        == 1
    )
    assert report.severity == "none"
    assert report.aggregate.evidence.status == "insufficient_evidence"


def test_archive_rejects_inconsistent_trace_without_publishing(tmp_path):
    seed = MemoryStore(tmp_path / "seed.sqlite")
    original = ExperimentArchive(tmp_path / "original")
    target = ExperimentArchive(tmp_path / "target")
    report = run_experiment([SEMANTIC], scripted, seed_corpus=seed, archive=original)
    (pair,) = report.pairs
    baseline = original.load_trace(pair.baseline.trial_id)
    drifted = original.load_trace(pair.drifted.trial_id)
    corrupted = baseline.model_copy(update={"trace": drifted.trace})
    with pytest.raises(ValueError, match="does not match"):
        target.save(report, (corrupted, drifted), ())
    assert not target.search()
    target.save(report, (baseline, drifted), ())
    assert target.get_report(report.experiment_id) == report
    with pytest.raises(FileExistsError):
        target.save(report, (baseline, drifted), ())
    assert target.load_trace(baseline.trial.trial_id) == baseline


def test_archive_evidence_leaves_version_one_report_unchanged(tmp_path):
    from driftguard_evals.regression.reports import ExperimentReport
    from driftguard_evals.sdk import archived_evidence

    archive = ExperimentArchive(tmp_path / "reports")
    report = run_experiment(
        [SEMANTIC],
        scripted,
        seed_corpus=MemoryStore(tmp_path / "seed.db"),
        archive=archive,
    )
    original = report.model_dump_json()
    restored = ExperimentReport.model_validate_json(original)
    assert restored.report_version == 1
    evidence = archived_evidence(archive, restored.pairs[0])
    assert evidence.correctness_regression
    assert evidence.evidence_version == 1
    assert archive.get_report(report.experiment_id).model_dump_json() == original
