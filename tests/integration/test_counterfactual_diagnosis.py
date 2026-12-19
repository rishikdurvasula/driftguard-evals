from pathlib import Path

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.diagnosis.engine import diagnose_trial
from driftguard_evals.diagnosis.evidence import (
    DiagnosisReport,
    DiagnosisSettings,
    Intervention,
    estimate_effects,
)
from driftguard_evals.diagnosis.replay import PaymentReplay, apply_intervention
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import ExperimentSettings
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.schemas import ToolCall

SCENARIO = load_payment_benchmark(
    Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"
)
NOTE = "create_payment amount uses cents."


class ContextScript(ScriptedModel):
    def __init__(self, *, drifted=True):
        super().__init__(())
        self.drifted = drifted

    def complete(self, messages, tools):
        if len(messages) > 2:
            return AssistantMessage(content="Payment submitted.")
        prompt = messages[0].content
        assert "expected_state" not in prompt
        assert "ground_truth" not in prompt
        amount = 2500 if not self.drifted or NOTE in prompt else 25
        return AssistantMessage(
            tool_calls=(
                ToolCall(
                    name="create_payment",
                    arguments={"sender": "A", "recipient": "B", "amount": amount},
                ),
            )
        )


def make_episode(content):
    return MemoryEpisode(
        content=content, provenance=MemoryProvenance(kind="curated", source="fixture")
    )


def setup_experiment(tmp_path, *, limit=3):
    corpus = MemoryStore(tmp_path / "seed.sqlite")
    supplied = tuple(
        map(
            make_episode,
            (
                "Portfolios use aliases.",
                "Logs are retained.",
                NOTE,
                "Calendars use UTC.",
            ),
        )
    )
    for episode in supplied[:-1] if limit == 1 else supplied:
        corpus.add(episode)
    archive = ExperimentArchive(tmp_path / "archive")
    experiment = run_experiment(
        [SCENARIO],
        lambda task, arm, seed: ContextScript(drifted=arm == "drifted"),
        seed_corpus=corpus,
        archive=archive,
        settings=ExperimentSettings(
            retrieval=RetrievalSettings(policy="recency", limit=limit)
        ),
    )
    trial_id = experiment.pairs[0].drifted.trial_id
    return corpus, archive, trial_id, supplied


def test_reconstruct_control_and_direct_removals_and_replacement(tmp_path):
    store, archive, trial_id, (outside, older, note, newest) = setup_experiment(
        tmp_path
    )
    replacement = make_episode("The current payment tool accepts whole dollars.")
    spec = Intervention(
        kind="replace", episode_ids=(note.memory_id,), replacement=replacement
    )
    report = diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: ContextScript(),
        output_directory=tmp_path / "diagnosis",
        interventions=(spec,),
        deterministic_model_key="context-script-v1",
    )
    decoded = DiagnosisReport.model_validate_json(
        (tmp_path / "diagnosis" / f"{report.diagnosis_id}.json").read_bytes()
    )
    assert decoded == report
    original = archive.load_trace(trial_id).trace
    records = {replay.replay_id: replay for replay in report.replays}
    by_spec = {
        item.intervention.model_dump_json(): item
        for item in report.ranked_interventions
    }
    replaced = by_spec[spec.model_dump_json()]
    (pair,) = replaced.pairs
    assert pair.control_reproduced_original
    assert records[pair.control.replay_id].trace.messages == original.messages
    assert (
        records[pair.control.replay_id].trace.initial_snapshot.state
        == original.initial_snapshot.state
    )
    edited = records[pair.intervention.replay_id].trace
    assert edited.memory_context.episodes == (newest, replacement, older)
    assert outside.content not in edited.messages[0].content
    assert replaced.effects.success_gain == 1
    assert replaced.effects.semantic_failure_reduction == 1
    assert replaced.effects.composite_score == pytest.approx(0.8)
    assert replaced.effects.independent_pairs == 0
    assert replaced.effects.success_gain_interval is None
    assert report.ranked_episodes[0].episode_id == note.memory_id
    assert not report.unexplored_ids
    assert any(
        len(item.intervention.episode_ids) > 1 for item in report.ranked_interventions
    )
    assert all(
        pair.control_reproduced_original
        for item in report.ranked_interventions
        for pair in item.pairs
    )
    assert store.list() == (newest, note, older, outside)


def test_hierarchical_priority_split_prune_and_budget(tmp_path):
    _, archive, trial_id, (_, _, note, _) = setup_experiment(tmp_path, limit=4)
    report = diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: ContextScript(),
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(exhaustive_limit=1, max_candidates=2, max_replays=4),
        deterministic_model_key="context-script-v1",
    )
    assert report.candidate_ids[0] == note.memory_id
    assert len(report.candidate_ids) == 2
    assert [decision.action for decision in report.decisions] == [
        "pilot",
        "split",
        "pilot",
        "skip_budget",
    ]
    assert report.stopping_reason == "budget_exhausted"
    assert note.memory_id not in report.unexplored_ids
    assert len(report.unexplored_ids) == 3
    assert sum(2 * len(item.pairs) for item in report.ranked_interventions) == 4

    # A model that preserves the original behavior provides no reason to split a large group.
    class FixedWrong(ContextScript):
        def complete(self, messages, tools):
            return ContextScript(drifted=False).complete(messages, tools)

    pruned = diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: FixedWrong(),
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(exhaustive_limit=1, max_candidates=3),
        deterministic_model_key="fixed-wrong-v1",
    )
    assert [decision.action for decision in pruned.decisions] == ["pilot", "prune"]
    assert len(pruned.unexplored_ids) == 4


def test_adaptive_allocation_favors_promising_interventions_without_counting_scripts(
    tmp_path,
):
    _, archive, trial_id, (_, _, note, _) = setup_experiment(tmp_path, limit=2)
    report = diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: ContextScript(),
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(
            max_replays=14, max_pairs=3, min_independent_pairs=1
        ),
        independent_units={1: "unit-a", 2: "unit-b", 3: "unit-c"},
    )
    extensions = [
        decision for decision in report.decisions if decision.action == "extend"
    ]
    assert extensions
    assert all(
        note.memory_id in decision.intervention.episode_ids for decision in extensions
    )
    assert all(
        item.effects.independent_pairs == 0 for item in report.ranked_interventions
    )
    assert all(
        not pair.control.cache_hit
        for item in report.ranked_interventions
        for pair in item.pairs
    )
    assert len(report.replays) == 14
    assert len({record.replay_id for record in report.replays}) == 14
    for item in report.ranked_interventions:
        assert [pair.seed for pair in item.pairs] == list(
            range(42, 42 + len(item.pairs))
        )


def test_cache_provenance_and_configuration_invalidation(tmp_path):
    _, archive, trial_id, (_, _, note, _) = setup_experiment(tmp_path, limit=1)
    output = tmp_path / "diagnosis"
    cache = {}
    calls = []

    def factory(settings, seed):
        assert settings == {"provider": "scripted"}
        calls.append(seed)
        return ContextScript()

    first = diagnose_trial(
        archive,
        trial_id,
        factory,
        output_directory=output,
        deterministic_model_key="v1",
        cache=cache,
    )
    second = diagnose_trial(
        archive,
        trial_id,
        factory,
        output_directory=output,
        deterministic_model_key="v1",
        cache=cache,
    )
    assert len(calls) == 2
    (first_pair,) = first.ranked_interventions[0].pairs
    (second_pair,) = second.ranked_interventions[0].pairs
    assert second_pair.control.cache_hit and second_pair.intervention.cache_hit
    assert first_pair.control.replay_id == second_pair.control.replay_id
    assert first_pair.intervention.replay_id == second_pair.intervention.replay_id
    assert second.ranked_interventions[0].effects.independent_pairs == 0

    source = archive.load_trace(trial_id).trace
    replay = PaymentReplay(source, first.seed_corpus_fingerprint, factory, "v1", cache)
    changed = apply_intervention(
        source.memory_context,
        Intervention(
            kind="replace",
            episode_ids=(note.memory_id,),
            replacement=make_episode("Whole dollars."),
        ),
    )
    context_reference, _, _ = replay.execute(changed, 42)
    seed_reference, _, _ = replay.execute(source.memory_context, 43)
    assert not context_reference.cache_hit and not seed_reference.cache_hit
    assert (
        context_reference.configuration_fingerprint
        != first_pair.intervention.configuration_fingerprint
    )
    assert (
        seed_reference.configuration_fingerprint
        != first_pair.control.configuration_fingerprint
    )
    diagnose_trial(
        archive,
        trial_id,
        factory,
        output_directory=output,
        deterministic_model_key="v2",
        cache=cache,
    )
    assert len(calls) == 6


def test_intervention_rejects_unseen_target_and_mismatched_model(tmp_path):
    _, archive, trial_id, (outside, _, _, _) = setup_experiment(tmp_path)
    with pytest.raises(ValueError, match="supplied episodes"):
        diagnose_trial(
            archive,
            trial_id,
            lambda settings, seed: ContextScript(),
            output_directory=tmp_path / "diagnosis",
            interventions=(
                Intervention(kind="remove", episode_ids=(outside.memory_id,)),
            ),
        )

    class WrongSettings(ContextScript):
        def settings(self):
            return {"provider": "wrong"}

    with pytest.raises(ValueError, match="model settings differ"):
        diagnose_trial(
            archive,
            trial_id,
            lambda settings, seed: WrongSettings(),
            output_directory=tmp_path / "diagnosis",
        )
    assert not (tmp_path / "diagnosis").exists()


def test_uncertainty_uses_only_declared_fresh_independent_pairs(tmp_path):
    _, archive, trial_id, _ = setup_experiment(tmp_path, limit=1)

    class SyntheticIndependentModel:
        def settings(self):
            return {"provider": "synthetic", "seed": self.seed}

        def __init__(self, seed, *, drifted=True):
            self.seed = seed
            self.script = ContextScript(drifted=drifted)

        def complete(self, messages, tools):
            return self.script.complete(messages, tools)

    seed = MemoryStore(tmp_path / "independent.sqlite")
    for episode in archive.load_seed_corpus(
        archive.load_trace(trial_id).trial.experiment_id
    )[::-1]:
        seed.add(episode)
    experiment = run_experiment(
        [SCENARIO],
        lambda task, arm, seed: SyntheticIndependentModel(
            seed, drifted=arm == "drifted"
        ),
        seed_corpus=seed,
        archive=archive,
        settings=ExperimentSettings(
            retrieval=RetrievalSettings(policy="recency", limit=1)
        ),
    )

    def factory(settings, seed):
        assert settings["seed"] == seed
        return SyntheticIndependentModel(seed)

    report = diagnose_trial(
        archive,
        experiment.pairs[0].drifted.trial_id,
        factory,
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(max_pairs=9, min_independent_pairs=8),
        independent_units={i: f"synthetic-unit-{i}" for i in range(1, 10)},
    )
    (evidence,) = report.ranked_interventions
    assert evidence.effects.independent_pairs == 8
    assert evidence.effects.success_gain_interval[0] > 0
    assert evidence.effects.success_gain_interval[1] == 1
    assert report.exploratory
    assert report.stopping_reason == "allocation_complete"
    assert len(evidence.pairs) == 8
    assert all(not pair.control.cache_hit for pair in evidence.pairs)


def test_effect_score_normalizes_tool_counts_and_keeps_raw_latency(tmp_path):
    _, archive, trial_id, _ = setup_experiment(tmp_path, limit=1)
    report = diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: ContextScript(),
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(max_pairs=1),
    )
    (result,) = report.ranked_interventions
    (pair,) = result.pairs
    executions = {execution.replay_id: execution for execution in report.replays}
    control = executions[pair.control.replay_id]
    treated = executions[pair.intervention.replay_id]
    executions[control.replay_id] = control.model_copy(
        update={
            "metrics": control.metrics.model_copy(
                update={
                    "tool_calls": 4,
                    "tool_failures": 2,
                    "operational_failure": True,
                    "semantic_failure": False,
                    "latency_seconds": 5.0,
                }
            ),
        }
    )
    executions[treated.replay_id] = treated.model_copy(
        update={
            "metrics": treated.metrics.model_copy(
                update={"tool_calls": 1, "latency_seconds": 2.0}
            ),
        }
    )
    effects = estimate_effects(result.pairs, executions, report.settings)
    assert effects.operational_failure_reduction == 1
    assert effects.semantic_failure_reduction == 0
    assert effects.normalized_tool_call_reduction == 0.75
    assert effects.latency_seconds_reduction == 3.0
    assert effects.control.mean_tool_failures == 2
    assert effects.composite_score == pytest.approx(0.70 + 0.15 + 0.05 * 0.75)
