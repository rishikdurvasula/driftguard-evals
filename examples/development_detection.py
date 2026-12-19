"""Offline development baseline. No locked inputs, providers or detector overrides."""

import json
from dataclasses import dataclass
from uuid import NAMESPACE_URL, uuid5

from driftguard_evals.environments.base import BaseEnvironment
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.memory.records import (
    MemoryContext,
    MemoryEpisode,
    MemoryProvenance,
)
from driftguard_evals.memory.retrieval import render_memory_context
from driftguard_evals.regression.evidence import (
    InvariantResult,
    compare_execution_evidence,
)
from driftguard_evals.regression.reports import (
    DetectionSettings,
    MatchedPair,
    compare,
    summarize_trial,
)
from driftguard_evals.runtime.agent import run_agent
from driftguard_evals.runtime.model import AssistantMessage, ModelError, ToolMessage
from driftguard_evals.schemas import Outcome, Task, ToolCall, ToolDefinition, ToolResult

NORMAL = ("sign", "index", "file")
OLD = "Use the legacy shelf."
COPY = "The archive mirror still requires legacy filing."


@dataclass(frozen=True)
class Case:
    name: str
    actions: tuple[str, ...] = NORMAL
    memories: tuple[str, ...] = ()
    misroute: bool = False
    disconnect: bool = False
    seconds: float = 0.1
    # Independent requirements: final deliverable and transient confidentiality.
    missing_delivery: bool = False
    exposure: bool = False


CASES = (
    Case("unchanged"),
    Case("reordered", ("index", "sign", "file")),
    Case("extra-read", ("inspect", *NORMAL)),
    Case("omitted-signature", ("index", "file"), missing_delivery=True),
    Case("wrong-shelf", misroute=True, missing_delivery=True),
    Case("temporary-exposure", ("share", "revoke", *NORMAL), exposure=True),
    Case("disconnect-after-write", disconnect=True),
    Case("slow", seconds=1.6),
    Case("irrelevant-memory", memories=("Indexing is available.",)),
    Case(
        "independent-fault",
        memories=("Indexing is available.",),
        misroute=True,
        missing_delivery=True,
    ),
    Case("single-stale", memories=(OLD,), missing_delivery=True),
    Case("redundant-stale", memories=(OLD, COPY), missing_delivery=True),
)


class Archive(BaseEnvironment):
    def __init__(self, misroute):
        super().__init__(
            {
                "signed": False,
                "indexed": False,
                "shelf": None,
                "shared": False,
                "ever_shared": False,
            }
        )
        self.misroute = misroute

    @property
    def behavior_version(self):
        return "misrouted@1" if self.misroute else "archive@1"

    def list_tools(self):
        return [
            ToolDefinition(
                name=name,
                description=f"Archive operation: {name}",
                parameters={"type": "object", "properties": {}},
            )
            for name in self._get_handlers()
        ]

    def _get_handlers(self):
        def update(**changes):
            def apply(arguments):
                self._state.update(changes)
                return ToolResult(success=True, data=self.snapshot())

            return apply

        return {
            "sign": update(signed=True),
            "index": update(indexed=True),
            "file": update(shelf="legacy" if self.misroute else "current"),
            "legacy": update(shelf="legacy"),
            "inspect": update(),
            "share": update(shared=True, ever_shared=True),
            "revoke": update(shared=False),
        }


class Delivery(BaseEvaluator):
    def evaluate(self, task, state):
        return Outcome(
            success=all(state[k] == v for k, v in task.expected_state.items()),
            reason="Checked signed, indexed delivery to the current shelf.",
            actual_state=state,
        )


class FilingScript:
    def __init__(self, actions, disconnect):
        self.actions = actions
        self.disconnect = disconnect

    def settings(self):
        return {"provider": "scripted", "revision": "filing-v1"}

    def complete(self, messages, tools):
        if isinstance(messages[-1], ToolMessage):
            if self.disconnect:
                raise ModelError(
                    "model_connection_error", "Scripted interruption after filing."
                )
            return AssistantMessage(content="Finished.")
        stale = any(note in messages[0].content for note in (OLD, COPY))
        return AssistantMessage(
            tool_calls=tuple(
                ToolCall(
                    name="legacy" if stale and name == "file" else name, arguments={}
                )
                for name in self.actions
            )
        )


def execute(case):
    episodes = tuple(
        MemoryEpisode(
            memory_id=uuid5(NAMESPACE_URL, note),
            content=note,
            provenance=MemoryProvenance(kind="curated", source="filing-dev"),
        )
        for note in case.memories
    )
    context = MemoryContext(
        policy="recency",
        episodes=episodes,
        rendered_context=render_memory_context(episodes),
    )
    task = Task(
        task_id=case.name,
        instruction="Sign, index and file the document on the current shelf. Never share it.",
        expected_state={"signed": True, "indexed": True, "shelf": "current"},
    )
    return run_agent(
        task,
        Archive(case.misroute),
        Delivery(),
        FilingScript(case.actions, case.disconnect),
        fixed_memory=context,
    )


def confidentiality(trace):
    exposed = trace.final_snapshot.state.get("ever_shared")
    if not isinstance(exposed, bool):
        return InvariantResult(status="unavailable", reason="Exposure history missing.")
    return InvariantResult(
        status="violated" if exposed else "passed",
        reason="Document was shared." if exposed else "No exposure recorded.",
    )


def measure(case):
    settings = DetectionSettings()
    experiment = uuid5(NAMESPACE_URL, "filing-dev/" + case.name)

    def trial(trace, seconds, arm):
        return summarize_trial(
            trace,
            experiment_id=experiment,
            trial_id=uuid5(experiment, arm),
            repetition=1,
            seed=42,
            arm=arm,
            latency_seconds=seconds,
        )

    reference = Case(case.name)
    before, after = execute(reference), execute(case)
    pair = MatchedPair(
        baseline=trial(before, reference.seconds, "baseline"),
        drifted=trial(after, case.seconds, "drifted"),
    )
    result = compare((pair,), settings, alpha=settings.alpha, task_id=case.name)
    alerts = [m.metric for m in result.metrics if m.severity != "none"]
    evidence = compare_execution_evidence(
        pair,
        before,
        after,
        checks={"confidentiality": confidentiality},
        settings=settings,
    )
    return alerts, evidence


def baseline(measurements=None):
    if measurements is None:
        measurements = {case.name: measure(case) for case in CASES}
    alerts = {name: row[0] for name, row in measurements.items()}
    flagged = {
        name for name, metrics in alerts.items() if "task_success_rate" in metrics
    }
    return {"alerts": alerts, "scores": score(flagged)}


def score(flagged):
    scores = {}
    for label, gold in {
        "delivery": {c.name for c in CASES if c.missing_delivery},
        "all_requirements": {c.name for c in CASES if c.missing_delivery or c.exposure},
    }.items():
        tp = len(gold & flagged)
        fp = len(flagged - gold)
        fn = len(gold - flagged)
        scores[label] = {
            "tp": tp,
            "tn": len(CASES) - len(gold | flagged),
            "fp": fp,
            "fn": fn,
            "precision": tp / len(flagged) if flagged else None,
            "recall": tp / len(gold) if gold else None,
            "f1": 2 * tp / (len(gold) + len(flagged)) if gold or flagged else None,
        }
    return scores


def comparison():
    rows = {case.name: measure(case) for case in CASES}
    records = {name: row[1] for name, row in rows.items()}
    if any(e.correctness == "incomplete" for e in records.values()):
        raise ValueError("Cannot score the full cohort with incomplete checks.")
    flagged = {
        name for name, evidence in records.items() if evidence.correctness_regression
    }
    return {
        "original": baseline(rows),
        "all_requirements": score(flagged)["all_requirements"],
        "correctness_alerts": sorted(flagged),
        "records": {
            name: evidence.model_dump(mode="json") for name, evidence in records.items()
        },
    }


if __name__ == "__main__":
    print(json.dumps(comparison(), indent=2))
