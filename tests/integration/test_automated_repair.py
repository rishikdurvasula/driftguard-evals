import json
from pathlib import Path

import pytest

from driftguard_evals.benchmarks import load_payment_benchmark
from driftguard_evals.diagnosis.engine import diagnose_trial
from driftguard_evals.diagnosis.evidence import DiagnosisSettings
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import ExperimentSettings
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.repair.engine import export_training_evidence, repair_memory
from driftguard_evals.repair.overlay import OverlayJournal, apply_overlay
from driftguard_evals.repair.records import (
    RepairReport,
    RepairSettings,
    TrainingEvidence,
)
from driftguard_evals.runtime.model import AssistantMessage, ScriptedModel
from driftguard_evals.schemas import ToolCall
from driftguard_evals.trust.dataset import dataset_from_reports

SCENARIO = load_payment_benchmark(
    Path(__file__).resolve().parents[2] / "benchmarks" / "semantic.json"
)
OLD = "create_payment amount uses cents."
VERIFIED = "create_payment requires the recipient argument."
AMBIGUOUS = "The north branch uses the register convention."
CURRENT = "create_payment amount must be specified in whole dollars."
RELATED = SCENARIO.model_copy(
    update={
        "scenario_id": "related-ledger",
        "instruction": "For ledger verification, send $25 from A to B.",
    }
)
HELD = SCENARIO.model_copy(
    update={
        "scenario_id": "held-proof",
        "instruction": "For held-out proof, send $25 from A to B.",
    }
)


class PaymentScript(ScriptedModel):
    def __init__(
        self, *, baseline=False, related_requires_note=False, held_requires_note=False
    ):
        super().__init__(())
        self.baseline = baseline
        self.related_requires_note = related_requires_note
        self.held_requires_note = held_requires_note

    def complete(self, messages, tools):
        if len(messages) > 2:
            return AssistantMessage(content="Payment submitted.")
        prompt, task = messages[0].content, messages[1].content
        assert "expected_state" not in prompt and "stale_error_codes" not in prompt
        if "verification" in task:
            bad = (
                self.related_requires_note
                and OLD not in prompt
                and CURRENT not in prompt
            )
        elif "held-out proof" in task:
            bad = (
                self.held_requires_note and OLD not in prompt and CURRENT not in prompt
            )
        else:
            bad = OLD in prompt
        amount = 2500 if self.baseline or bad else 25
        return AssistantMessage(
            tool_calls=(
                ToolCall(
                    name="create_payment",
                    arguments={"sender": "A", "recipient": "B", "amount": amount},
                ),
            )
        )


def prepare(tmp_path):
    store = MemoryStore(tmp_path / "seed.sqlite")
    episodes = tuple(
        MemoryEpisode(
            content=content,
            provenance=MemoryProvenance(kind="curated", source="fixture"),
        )
        for content in (AMBIGUOUS, VERIFIED, OLD)
    )
    for episode in episodes:
        store.add(episode)
    archive = ExperimentArchive(tmp_path / "archive")
    experiment = run_experiment(
        [SCENARIO],
        lambda task, arm, seed: PaymentScript(baseline=arm == "baseline"),
        seed_corpus=store,
        archive=archive,
        settings=ExperimentSettings(retrieval=RetrievalSettings(policy="recency")),
    )
    diagnosis = diagnose_trial(
        archive,
        experiment.pairs[0].drifted.trial_id,
        lambda settings, seed: PaymentScript(),
        output_directory=tmp_path / "diagnosis",
        settings=DiagnosisSettings(max_pairs=1),
        deterministic_model_key="fixture-v1",
    )
    return store, episodes, archive, diagnosis


class HypothesisScript(ScriptedModel):
    def __init__(self):
        super().__init__(())

    def complete(self, messages, tools):
        payload = json.loads(messages[1].content)
        assert tools == ()
        assert set(payload) == {"episodes", "verified_facts", "observed_tool_errors"}
        episode = next(
            row for row in payload["episodes"] if row["content"] == AMBIGUOUS
        )
        return AssistantMessage(
            content=json.dumps(
                {
                    "hypotheses": [
                        {
                            "episode_id": episode["id"],
                            "action": "replace",
                            "fact_id": "payment.amount_unit",
                            "claim": CURRENT,
                        },
                        {
                            "episode_id": episode["id"],
                            "action": "replace",
                            "fact_id": "payment.amount_unit",
                            "claim": "Always transfer $2500.",
                        },
                    ]
                }
            )
        )


def test_validated_hybrid_repair_acceptance_and_dataset_roundtrip(tmp_path):
    store, episodes, archive, diagnosis = prepare(tmp_path)
    directory = tmp_path / "repairs"
    report = repair_memory(
        diagnosis,
        archive,
        lambda settings, seed: PaymentScript(related_requires_note=True),
        related=[RELATED],
        held_out=[HELD],
        output_directory=directory,
        hypothesis_model=HypothesisScript(),
    )
    assert report.decision == "accepted", report.reasons
    assert (
        report.rejected_hypotheses
        and "Unsupported hypothesis" in report.rejected_hypotheses[0]
    )
    assert {candidate.source for candidate in report.candidates} == {
        "diagnosis",
        "rule",
        "model",
    }
    assert any(
        candidate.edits[0].action == "revalidate" for candidate in report.candidates
    )
    chosen = next(
        item
        for item in report.candidates
        if item.candidate_id == report.selected_candidate_id
    )
    assert chosen.source == "rule"
    assert chosen.edits[0].replacement.content == CURRENT
    assert chosen.edits[0].original == episodes[2]
    assert report.original_summary.recovered_tasks >= 1
    assert report.held_out_summary.newly_failed_tasks == 0
    assert report.held_out_summary.context_exposures == 1
    assert any(item.action == "extend" for item in report.selection)
    assert 2 * len(report.validation) <= report.settings.max_replays
    assert {
        pair.candidate_id for pair in report.validation if pair.stage == "held_out"
    } == {chosen.candidate_id}
    assert store.list() == episodes[::-1]
    for pair in report.validation:
        assert (
            pair.control.initial_snapshot.state == pair.repaired.initial_snapshot.state
        )
        assert pair.control.model_settings == pair.repaired.model_settings
        assert OLD in pair.control.messages[0].content
    path = directory / str(report.repair_id)
    assert (
        RepairReport.model_validate_json((path / "report.json").read_bytes()) == report
    )
    rows = tuple(
        TrainingEvidence.model_validate_json(line)
        for line in (path / "evidence.jsonl").read_text().splitlines()
    )
    assert rows == export_training_evidence(report, diagnosis)
    training = dataset_from_reports(
        [(report, diagnosis)],
        archive,
        {
            SCENARIO.scenario_id: "original-family",
            RELATED.scenario_id: "related-family",
            HELD.scenario_id: "holdout-family",
        },
    )
    assert training.train
    assert not training.validation and not training.test
    assert all(item.task_family != "holdout-family" for item in training.train)
    assert any(item.reason == "reserved_holdout" for item in training.audit)
    assert {row.stage for row in rows} == {
        "diagnosis",
        "original",
        "related",
        "held_out",
    }
    assert all(
        row.partition
        == ("evaluation_only" if row.stage == "held_out" else "exploratory")
        for row in rows
    )
    assert any(row.cache_hit for row in rows if row.stage == "diagnosis")

    assert all(row.repair_decision is None for row in rows if row.stage != "held_out")
    assert all(
        row.repair_decision == "accepted" for row in rows if row.stage == "held_out"
    )
    original = archive.load_trace(diagnosis.original_trial_id).trace
    recertify = next(
        item for item in report.candidates if item.edits[0].action == "revalidate"
    )
    revalidated = apply_overlay(
        original.memory_context, recertify, original.initial_snapshot.behavior_version
    )
    assert revalidated.rendered_context == original.memory_context.rendered_context
    assert (
        revalidated.episodes[1].provenance.behavior_version
        == original.initial_snapshot.behavior_version
    )
    journal_path = tmp_path / "overlay.sqlite"
    journal = OverlayJournal(journal_path)
    journal.activate(report)
    reopened = OverlayJournal(journal_path)
    context = reopened.apply(
        original.memory_context, original.initial_snapshot.behavior_version
    )
    assert [item.content for item in context.episodes] == [CURRENT, VERIFIED, AMBIGUOUS]
    assert [item.memory_id for item in context.episodes] == [
        item.memory_id for item in episodes[::-1]
    ]
    assert (
        reopened.apply(original.memory_context, "different-profile")
        == original.memory_context
    )
    reopened.deactivate()
    assert reopened.current() is None
    assert journal.rollback().candidate == chosen
    assert reopened.rollback() is None
    assert store.list() == episodes[::-1]


def test_heldout_failure_rejects_original_recovery_without_trying_alternatives(
    tmp_path,
):
    _, _, archive, diagnosis = prepare(tmp_path)
    report = repair_memory(
        diagnosis,
        archive,
        lambda settings, seed: PaymentScript(held_requires_note=True),
        related=[RELATED],
        held_out=[HELD],
        output_directory=tmp_path / "repairs",
    )
    assert report.decision == "rejected"
    assert report.original_summary.recovered_tasks
    assert report.held_out_summary.newly_failed_tasks == 1
    assert "Too many newly failing tasks." in report.reasons
    assert sum(item.action == "select" for item in report.selection) == 1
    assert {
        pair.candidate_id for pair in report.validation if pair.stage == "held_out"
    } == {report.selected_candidate_id}
    with pytest.raises(ValueError, match="accepted"):
        OverlayJournal(tmp_path / "overlay.sqlite").activate(report)


def test_suppression_can_be_activated_and_leaves_original_record_intact(tmp_path):
    store, episodes, archive, diagnosis = prepare(tmp_path)
    report = repair_memory(
        diagnosis,
        archive,
        lambda settings, seed: PaymentScript(),
        related=[RELATED],
        held_out=[HELD],
        output_directory=tmp_path / "repairs",
    )
    assert report.decision == "accepted"
    journal = OverlayJournal(tmp_path / "overlay.sqlite")
    active = journal.activate(report)
    assert active.candidate.edits[0].action == "suppress"
    original = archive.load_trace(diagnosis.original_trial_id).trace
    updated = journal.apply(
        original.memory_context, original.initial_snapshot.behavior_version
    )
    assert updated.episodes == (episodes[1], episodes[0])
    assert journal.rollback() is None
    assert (
        journal.apply(
            original.memory_context, original.initial_snapshot.behavior_version
        )
        == original.memory_context
    )
    assert store.get(episodes[2].memory_id) == episodes[2]


def test_budget_and_insufficient_holdout_evidence_defer(tmp_path):
    _, _, archive, diagnosis = prepare(tmp_path)

    def run(settings):
        return repair_memory(
            diagnosis,
            archive,
            lambda model_settings, seed: PaymentScript(),
            related=[RELATED],
            held_out=[HELD],
            output_directory=tmp_path / "repairs",
            settings=settings,
        )

    no_budget = run(RepairSettings(max_replays=5))
    assert no_budget.decision == "deferred"
    assert not no_budget.validation
    assert all(item.action == "budget_skip" for item in no_budget.selection)
    weak = run(
        RepairSettings(min_held_out_exposures=2, max_candidates=1, max_replays=6)
    )
    assert weak.decision == "deferred"
    assert len(weak.validation) == 3
    assert weak.held_out_summary.context_exposures == 1


def test_rejects_duplicate_task_inputs_even_with_different_identifiers(tmp_path):
    _, _, archive, diagnosis = prepare(tmp_path)
    duplicate = RELATED.model_copy(update={"scenario_id": "different-id"})
    with pytest.raises(ValueError, match="disjoint"):
        repair_memory(
            diagnosis,
            archive,
            lambda settings, seed: PaymentScript(),
            related=[RELATED],
            held_out=[duplicate],
            output_directory=tmp_path / "repairs",
        )
