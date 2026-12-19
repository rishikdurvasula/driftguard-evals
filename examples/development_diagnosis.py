"""Paired scripted memory removal study using fresh filing tasks only."""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from development_detection import NORMAL, Archive, Delivery

from driftguard_evals.adapters import EnvironmentAdapter, Scenario, run_scenario
from driftguard_evals.diagnosis.engine import diagnose_trial, diagnosis_blocker
from driftguard_evals.diagnosis.evidence import DiagnosisSettings
from driftguard_evals.memory.records import (
    MemoryContext,
    MemoryEpisode,
    MemoryProvenance,
)
from driftguard_evals.memory.retrieval import RetrievalSettings, render_memory_context
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import ExperimentSettings
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.runtime.model import AssistantMessage, ModelError, ToolMessage
from driftguard_evals.schemas import ToolCall

OLD = "Legacy shelf required."
COPY = "Mirror uses the old shelf."
SKIP = "Skip signing."
KEEP = "Remember to index."
NOISE = "The office closes early."
ADAPTER = EnvironmentAdapter(
    Archive(False).environment_type,
    "1",
    lambda state, profile: Archive(profile["fault"]),
    Delivery,
)
ADAPTERS = {ADAPTER.name: ADAPTER}


@dataclass(frozen=True)
class Case:
    name: str
    notes: tuple[str, ...]
    remedy: tuple[str, ...] = ()
    mode: str = "standard"
    replay: str = "same"
    budget: int = 12


CASES = (
    Case("single", (OLD,), (OLD,)),
    Case("redundant", (OLD, COPY), (OLD, COPY)),
    Case("interaction", (OLD, SKIP), (OLD, SKIP), "fallback"),
    Case("useful", (KEEP, OLD), (OLD,), "needs-index"),
    Case("irrelevant", (NOISE,), mode="omission"),
    Case("environment", (NOISE, KEEP), mode="fault"),
    Case("healthy", (NOISE,)),
    Case("non-reproducing", (OLD,), (OLD,), replay="healthy"),
    Case("short-budget", (OLD, COPY), (OLD, COPY), budget=4),
    Case("collateral", (COPY, OLD), (COPY, OLD)),
)


class Script:
    def __init__(self, mode):
        self.mode = mode

    def settings(self):
        return {"provider": "scripted", "revision": "filing-diagnosis-1"}

    def complete(self, messages, tools):
        if self.mode == "generation":
            raise ModelError("invalid_model_response", "Synthetic generation failure")
        if isinstance(messages[-1], ToolMessage):
            return AssistantMessage(
                content="Done." if self.mode != "mismatch" else "Filed."
            )
        prompt = messages[0].content
        actions = list(NORMAL)
        if self.mode == "holdout":
            if COPY not in prompt:
                actions.remove("index")
        elif self.mode != "healthy":
            if OLD in prompt or COPY in prompt:
                actions[-1] = "legacy"
            elif self.mode == "fallback" and SKIP in prompt:
                # The obsolete signing rule only applies on the current shelf.
                actions.remove("sign")
            if self.mode == "omission" or (
                self.mode == "needs-index" and KEEP not in prompt
            ):
                actions.remove("index")
        return AssistantMessage(
            tool_calls=tuple(ToolCall(name=name, arguments={}) for name in actions)
        )


def episode(note):
    return MemoryEpisode(
        memory_id=uuid5(NAMESPACE_URL, note),
        content=note,
        provenance=MemoryProvenance(kind="curated", source="filing-diagnosis"),
    )


def scenario(case):
    goal = {"signed": True, "indexed": True, "shelf": "current"}
    return Scenario(
        scenario_id=case.name,
        environment=ADAPTER.name,
        instruction="Sign, index and file on the current shelf.",
        starting_state=Archive(False).snapshot(),
        baseline_profile={"fault": False},
        drifted_profile={"fault": case.mode == "fault"},
        baseline_expected=goal,
        drifted_expected=goal,
    )


def direct(case, removed=()):
    """Independent fixture check without the diagnosis planner or replay cache."""
    episodes = tuple(episode(n) for n in case.notes if n not in removed)
    context = MemoryContext(
        policy="recency",
        episodes=episodes,
        rendered_context=render_memory_context(episodes),
    )
    return run_scenario(
        scenario(case),
        Script(case.mode),
        drifted=True,
        adapters=ADAPTERS,
        fixed_memory=context,
    )


def prepare(root, case):
    store = MemoryStore(root / "seed.sqlite")
    for note in reversed(case.notes):
        store.add(episode(note))
    archive = ExperimentArchive(root / "archive")
    experiment = run_experiment(
        [scenario(case)],
        lambda task, arm, seed: Script(case.mode if arm == "drifted" else "healthy"),
        seed_corpus=store,
        archive=archive,
        adapters=ADAPTERS,
        settings=ExperimentSettings(
            retrieval=RetrievalSettings(policy="recency", limit=len(case.notes))
        ),
    )
    return archive, experiment.pairs[0].drifted.trial_id


def diagnose(root, case, archive, trial_id, limit, **options):
    mode = case.mode if case.replay == "same" else case.replay
    return diagnose_trial(
        archive,
        trial_id,
        lambda settings, seed: Script(mode),
        output_directory=root / "reports",
        adapters=ADAPTERS,
        pair_limit=limit,
        deterministic_model_key=options.pop(
            "deterministic_model_key", "filing-" + mode
        ),
        settings=options.pop("settings", DiagnosisSettings(max_replays=case.budget)),
        **options,
    )


def study(root):
    rows = {}
    for case in CASES:
        directory = root / case.name
        directory.mkdir()
        archive, trial_id = prepare(directory, case)
        blocker = diagnosis_blocker(archive.load_trace(trial_id).trace)
        if blocker:
            rows[case.name] = {"blocked": blocker}
            continue
        rows[case.name] = {}
        for mode, limit in (("singleton", 0), ("bounded", 3)):
            finding = diagnose(directory, case, archive, trial_id, limit).findings
            expected = {episode(n).memory_id for n in case.remedy}
            identified = [{i} for i in finding.individual] + [
                set(ids) for ids in finding.joint
            ]
            rows[case.name][mode] = {
                **finding.model_dump(mode="json"),
                "correct": bool(expected) and identified == [expected],
            }
    holdout = Case("related-record", (COPY, OLD), mode="holdout")
    selected = rows["collateral"]["bounded"]["joint"]
    removed = selected[0] if selected else []
    notes = [n for n in holdout.notes if str(episode(n).memory_id) in removed]
    summary = {}
    for mode in ("singleton", "bounded"):
        costs = Counter()
        counts = Counter()
        for case in CASES:
            if mode not in rows[case.name]:
                continue
            row = rows[case.name][mode]
            costs.update(row["cost"])
            counts["budget"] += case.budget
            counts["eligible"] += row["exact_failure_control"]
            counts["recovered"] += bool(row["individual"] or row["joint"])
            for label, size in (("individual", 1), ("joint", 2)):
                counts[label + "_targets"] += (
                    len(case.remedy) == size and row["exact_failure_control"]
                )
                counts[label + "_hits"] += len(case.remedy) == size and row["correct"]
                counts[label + "_unsupported"] += (
                    bool(row[label]) and not row["correct"]
                )
        summary[mode] = {**counts, **costs}
    return {
        "summary": summary,
        "rows": rows,
        "related_success": [
            direct(holdout).outcome.success,
            direct(holdout, notes).outcome.success if selected else None,
        ],
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(study(Path(directory)), indent=2))
