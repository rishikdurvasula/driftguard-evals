from pathlib import Path
from uuid import uuid4

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.diagnosis.evidence import ReplayMetrics
from driftguard_evals.memory.records import (
    MemoryContext,
    MemoryEpisode,
    MemoryProvenance,
)
from driftguard_evals.memory.retrieval import render_memory_context
from driftguard_evals.repair.records import TrainingEvidence
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.runtime.payment_benchmark import run_payment_benchmark
from driftguard_evals.trust.baselines import InterventionRuleBaseline, NeighborBaseline
from driftguard_evals.trust.dataset import build_dataset
from driftguard_evals.trust.records import TrustDataset, TrustPrediction
from driftguard_evals.trust.training import (
    Preprocessing,
    load_predictor,
    predictive_metrics,
    train_trust_policy,
)

SCENARIO = load_payment_benchmark(
    Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"
)


class FakeEmbedder:
    def settings(self):
        return {"provider": "deterministic_fixture"}

    def embed(self, text):
        return (1.0, 1.0) if "payment" in text else (1.0, 0.0)


def evidence(
    task, content, *, episode=None, diagnosis=None, others=(), action="remove"
):
    episode = episode or MemoryEpisode(
        content=content,
        provenance=MemoryProvenance(kind="experience", source="experiment"),
    )
    supplied = (episode, *others)
    scenario = SCENARIO.model_copy(update={"scenario_id": task})
    trace = run_payment_benchmark(
        scenario,
        ScriptedModel((AssistantMessage(content="No action."),)),
        drifted=True,
        fixed_memory=MemoryContext(
            policy="recency",
            episodes=supplied,
            rendered_context=render_memory_context(supplied),
        ),
    )
    before = ReplayMetrics.from_trace(trace, 1.0)
    row = TrainingEvidence(
        repair_id=uuid4(),
        diagnosis_id=diagnosis or uuid4(),
        experiment_id=uuid4(),
        original_trial_id=uuid4(),
        task_id=task,
        behavior_version=trace.initial_snapshot.behavior_version,
        stage="diagnosis",
        partition="exploratory",
        action=action,
        episode_ids=tuple(item.memory_id for item in supplied),
        control_trace_id=trace.initial_snapshot.snapshot_id,
        intervention_trace_id=uuid4(),
        control=before,
        intervention=before.model_copy(update={"success": True}),
        context_changed=True,
        control_reproduced_original=True,
    )
    return row, trace, episode


def build(items, families, extra=()):
    return build_dataset(
        [*(row for row, _, _ in items), *extra],
        {row.control_trace_id: trace for row, trace, _ in items},
        {row.experiment_id: (episode.memory_id,) for row, _, episode in items},
        families,
        embedder=FakeEmbedder(),
    )


def test_labels_confidence_and_grouped_splits_from_pre_execution_inputs():
    fixtures = [evidence(f"task{i}", f"Historical episode {i}.") for i in range(5)]
    first, _, episode = fixtures[0]
    linked = evidence("alternate", episode.content, episode=episode)
    same_family = evidence("related", "Different contents for related task.")
    group_only = evidence("group", "Another group.", others=(episode,))
    holdout = first.model_copy(
        update={"task_id": "locked", "partition": "evaluation_only"}
    )
    families = {f"task{i}": f"family{i}" for i in range(5)} | {
        "alternate": "alternate",
        "related": "family0",
        "group": "family-group",
        "locked": "holdout",
    }
    all_items = [*fixtures, linked, same_family, group_only]
    dataset = build(all_items, families, extra=(holdout, first))
    assert dataset == build(list(reversed(all_items)), families, extra=(first, holdout))
    assert TrustDataset.model_validate_json(dataset.model_dump_json()) == dataset
    assert dataset.train and dataset.validation and dataset.test
    partitions = [dataset.train, dataset.validation, dataset.test]
    for index, split in enumerate(partitions):
        for other in partitions[index + 1 :]:
            assert {item.group for item in split}.isdisjoint(
                item.group for item in other
            )
            assert {item.episode_id for item in split}.isdisjoint(
                item.episode_id for item in other
            )
    rows = [row for split in partitions for row in split]
    first_group = next(row.group for row in rows if row.episode_id == episode.memory_id)
    assert {
        row.group for row in rows if row.task_family in {"family0", "alternate"}
    } == {first_group}
    assert len(rows) == 7
    assert {item.reason for item in dataset.audit} == {
        "eligible",
        "reserved_holdout",
        "group_only",
        "cached_or_duplicate",
    }
    assert all(
        item.action == "suppress" and item.utility == -1 and item.weight == 0.35
        for item in rows
    )
    assert all(
        item.features.recency == 1 and item.features.similarity is not None
        for item in rows
    )
    assert all(item.utility_interval is None for item in rows)
    pre = Preprocessing.fit(dataset.train)
    expected = tuple(
        sum(column) / len(dataset.train)
        for column in zip(
            *(item.features.vector() for item in dataset.train), strict=True
        )
    )
    assert pre.mean == expected
    baseline = NeighborBaseline(dataset.train)
    observational = NeighborBaseline(dataset.train, observational=True)
    rule = InterventionRuleBaseline(dataset.train)
    assert observational.predict(rows[0].features).action == "revalidate"
    assert baseline.predict(rows[0].features).action == "suppress"
    assert rule.predict(rows[0].features).action == "suppress"


def test_heldout_family_is_reserved_and_conflicting_actions_are_masked(tmp_path):
    row, trace, episode = evidence("visible", "Current account note.")
    replacement = row.model_copy(
        update={"action": "replace", "intervention_trace_id": uuid4()}
    )
    uninformative = row.model_copy(
        update={
            "intervention_trace_id": uuid4(),
            "intervention": row.control,
        }
    )
    heldout = row.model_copy(
        update={"task_id": "heldout", "partition": "evaluation_only"}
    )
    items = [(row, trace, episode)]
    excluded = build(
        items, {"visible": "shared", "heldout": "shared"}, extra=(heldout,)
    )
    assert not excluded.train and all(
        item.reason == "reserved_holdout" for item in excluded.audit
    )
    mixed = build(items, {"visible": "screen"}, extra=(replacement, uninformative))
    (example,) = mixed.train
    assert example.utility == pytest.approx(-2 / 3)
    assert example.action is None
    assert example.weight == pytest.approx(0.35 * 2 / 3)
    assert load_predictor(tmp_path / "missing.pt") is None
    with pytest.raises(ValueError, match="Insufficient"):
        train_trust_policy(mixed, tmp_path / "training")


def test_predictive_metrics_report_calibration_and_separate_head_masks():
    fixture = evidence("task", "Historical procedure.")
    (row,) = build([fixture], {"task": "family"}).train
    prediction = TrustPrediction(utility=-0.5, probabilities=(0.1, 0.1, 0.8))
    metrics = predictive_metrics((row,), (prediction,))
    assert metrics.accuracy == metrics.macro_f1 == 1
    assert metrics.brier_score == pytest.approx(0.06)
    assert metrics.expected_calibration_error == pytest.approx(0.2)
    assert metrics.utility_rmse == 0.5
    utility_only = predictive_metrics((row,), (TrustPrediction(utility=-1),))
    assert utility_only.action_rows == 0 and utility_only.utility_rmse == 0
