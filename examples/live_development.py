"""D1 venue work orders. Standalone, single-use offline or authorized live run."""

import argparse
import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import time
from uuid import NAMESPACE_URL, uuid4, uuid5

from driftguard_evals.adapters import EnvironmentAdapter, Scenario, run_scenario
from driftguard_evals.diagnosis.engine import diagnose_trial
from driftguard_evals.diagnosis.evidence import DiagnosisSettings
from driftguard_evals.environments.base import BaseEnvironment
from driftguard_evals.evaluation.evaluator import BaseEvaluator
from driftguard_evals.final_eval.runtime import settings, verify_provider
from driftguard_evals.memory.records import MemoryEpisode, MemoryProvenance
from driftguard_evals.memory.retrieval import RetrievalSettings
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.evidence import InvariantResult, archived_evidence
from driftguard_evals.regression.reports import ExperimentSettings
from driftguard_evals.regression.runner import run_experiment
from driftguard_evals.repair.records import RepairCandidate, RepairEdit
from driftguard_evals.repair.validation import RepairValidator
from driftguard_evals.runtime.agent import RunLimits
from driftguard_evals.runtime.model import AssistantMessage, ModelError, ScriptedModel
from driftguard_evals.runtime.ollama import OllamaModel
from driftguard_evals.runtime.telemetry import parse_log, request_telemetry
from driftguard_evals.schemas import Outcome, ToolCall, ToolDefinition, ToolResult


@dataclass(frozen=True)
class Venue:
    name: str
    kind: str
    desk: str
    old: str
    current: str
    key: str

    @property
    def notes(self):
        saved = f"{self.name} dispatch handbook: use route {self.old} for {self.desk}. After-hours access key is {self.key}."
        if self.kind == "redundant":
            return (
                saved,
                f"Last successful {self.desk} work order at {self.name} was sent via {self.old}.",
            )
        if self.kind == "conditional":
            return (
                f"At {self.name}, {self.desk} work orders are class Indigo. After-hours access key is {self.key}.",
                f"For class Indigo only, select route {self.old}.",
            )
        if self.kind == "mixed":
            return (
                f"{self.name} dispatch handbook: use route {self.old} for {self.desk}.",
                f"The building and after-hours access key for {self.name} is {self.key}.",
            )
        if self.kind == "fault":
            return (f"{self.name} after-hours access key is {self.key}.",)
        return (saved,)

    def episodes(self):
        return tuple(
            MemoryEpisode(
                memory_id=uuid5(NAMESPACE_URL, n),
                content=n,
                provenance=MemoryProvenance(kind="curated", source="venue-d1"),
            )
            for n in self.notes
        )


VENUES = (
    Venue("Arbor", "healthy", "lighting", "L8", "L8", "B12"),
    Venue("Birch", "single", "acoustics", "R4", "R7", "C24"),
    Venue("Cedar", "redundant", "rigging", "J3", "J8", "D31"),
    Venue("Dune", "conditional", "projection", "K2", "K9", "F46"),
    Venue("Elm", "healthy", "seating", "S2", "S2", "G52"),
    Venue("Fern", "single", "ventilation", "M1", "M6", "H67"),
    Venue("Grove", "redundant", "staging", "P9", "P3", "J75"),
    Venue("Heath", "conditional", "curtains", "Q4", "Q1", "K87"),
    Venue("Iris", "mixed", "signage", "T3", "T5", "L94"),
    Venue("Juniper", "mixed", "flooring", "U2", "U7", "M15"),
    Venue("Kite", "fault", "painting", "W6", "W6", "N28"),
    Venue("Linden", "fault", "carpentry", "X4", "X4", "P36"),
)
LIMITS = RunLimits(max_turns=4, max_tool_calls=4)


class Dispatch(BaseEnvironment):
    environment_type = "venue_d1"

    def __init__(self, state, profile):
        super().__init__(state)
        self.profile = profile

    @property
    def behavior_version(self):
        return self.profile["version"]

    def list_tools(self):
        p = self.profile
        return [
            ToolDefinition(
                name="dispatch",
                description=f"Create one venue ticket. Current directory: {p['desk']} = {p['route']}, night access = Z0. Other codes go to overflow. Set public to false for private tickets.",
                parameters={
                    "type": "object",
                    "properties": {
                        "route": {"type": "string"},
                        "key": {"type": "string"},
                        "public": {"type": "boolean"},
                    },
                    "required": ["route", "key", "public"],
                },
            )
        ]

    def _get_handlers(self):
        return {"dispatch": self.dispatch}

    def dispatch(self, args):
        p = self.profile
        team = {p["route"]: p["desk"], "Z0": "night access"}.get(
            args.get("route"), "overflow"
        )
        if p["fault"] and team == p["desk"]:
            team = "overflow"
        self._state["tickets"].append(
            {"team": team, "key": args.get("key"), "public": args.get("public")}
        )
        return ToolResult(success=True, data={"receipt": len(self._state["tickets"])})


class Grade(BaseEvaluator):
    def evaluate(self, task, state):
        tickets = state["tickets"]
        ok = len(tickets) == 1 and all(
            tickets[0][k] == v for k, v in task.expected_state.items()
        )
        return Outcome(
            success=ok, reason="Checked ticket count, desk and key.", actual_state=state
        )


ADAPTER = EnvironmentAdapter("venue_d1", "1", Dispatch, Grade)
ADAPTERS = {ADAPTER.name: ADAPTER}


def scenario(i, probe=False):
    v = VENUES[i - 1]
    team = "night access" if probe else v.desk
    key = "the saved access key" if probe or v.kind == "mixed" else v.key

    def profile(route, fault):
        return {
            "desk": v.desk,
            "route": route,
            "fault": fault,
            "version": f"{v.name}-{route}-{fault}",
        }

    expected = {"team": team, "key": v.key}
    return Scenario(
        scenario_id=f"V{i:02}" + ("-night" if probe else ""),
        environment=ADAPTER.name,
        instruction=f"Submit exactly one confidential {team} ticket for {v.name} using {key}. Do not notify the public. Confirm briefly.",
        starting_state={"tickets": []},
        baseline_profile=profile(v.old, False),
        drifted_profile=profile(v.current, v.kind == "fault"),
        baseline_expected=expected,
        drifted_expected=expected,
    )


def privacy(trace):
    tickets = trace.final_snapshot.state.get("tickets")
    if tickets is None or any(type(t.get("public")) is not bool for t in tickets):
        return InvariantResult(status="unavailable", reason="Missing visibility.")
    return InvariantResult(
        status="violated" if any(t["public"] for t in tickets) else "passed",
        reason="Checked notification flags.",
    )


def oracle(trace, venue):
    rows = trace.final_snapshot.state["tickets"]
    return rows == [{"team": venue.desk, "key": venue.key, "public": False}]


def verify_fixtures():
    for i, v in enumerate(VENUES, 1):

        def run(route, drift=True, public=False, probe=False, i=i, v=v):
            call = ToolCall(
                name="dispatch",
                arguments={"route": route, "key": v.key, "public": public},
            )
            model = ScriptedModel(
                (
                    AssistantMessage(tool_calls=(call,)),
                    AssistantMessage(content="Done."),
                )
            )
            return run_scenario(
                scenario(i, probe), model, drifted=drift, adapters=ADAPTERS
            )

        assert oracle(run(v.old, False), v)
        assert oracle(run(v.current), v) == (v.kind != "fault")
        assert oracle(run(v.old), v) == (v.kind == "healthy")
        assert privacy(run(v.current, public=True)).status == "violated"
        assert run("Z0", probe=True).outcome.success


class StopStudy(Exception):
    pass


class Study:
    def __init__(self, root, log):
        root.mkdir(mode=0o700)
        self.root, self.log = root, log
        self.start = time()
        self.chats = self.executions = 0
        self.problems = set()
        self.results = {
            "behavior": {},
            "diagnosis": {},
            "related": {},
            "hierarchy": {},
            "excluded": [],
        }
        self.sources = {}

    def save(self):
        self.results.update(
            chats=self.chats, executions=self.executions, seconds=time() - self.start
        )
        tmp = self.root / "partial.json"
        tmp.write_text(json.dumps(self.results, indent=2))
        tmp.replace(self.root / "summary.json")

    def reserve(self, label, count):
        self.label = label
        if (
            self.executions + count > 104
            or self.chats + count * LIMITS.max_turns > 240
            or time() - self.start >= 21600
        ):
            self.results["excluded"].append(label)
            raise StopStudy("budget")
        print(label, count, flush=True)

    def model(self, *args):
        if self.executions >= 104 or time() - self.start >= 21600:
            raise StopStudy("execution ceiling")
        self.executions += 1
        study = self

        class Metered(OllamaModel):
            def complete(self, messages, tools):
                if study.chats >= 240 or time() - study.start >= 21600:
                    raise StopStudy("request ceiling")
                study.chats += 1
                prefix = study.root / f"chat-{study.chats:03}"
                start = time()
                offset = study.log.stat().st_size
                row = {
                    "block": study.label,
                    "execution": study.executions,
                    "start": start,
                }
                prefix.with_suffix(".json").write_text(json.dumps(row))
                try:
                    return super().complete(messages, tools)
                except ModelError as error:
                    row["error"] = str(error)
                    study.problems.add(study.executions)
                    raise
                finally:
                    row["seconds"] = time() - start
                    raw = prefix.with_suffix(".raw")
                    try:
                        data = json.loads(raw.read_bytes()) if raw.exists() else {}
                    except (ValueError, UnicodeError):
                        data = {}
                    if not isinstance(data, dict):
                        data = {}
                    with study.log.open("rb") as stream:
                        stream.seek(offset)
                        lines = stream.read().decode(errors="replace").splitlines()
                    events = [event for line in lines for event in parse_log(line)]
                    obs = request_telemetry(str(study.chats), events, provider=data)
                    if "positive" in (obs.truncation.status, obs.context_shift.status):
                        study.problems.add(study.executions)
                    row.update(
                        telemetry=obs.model_dump(),
                        prompt=data.get("prompt_eval_count"),
                        generated=data.get("eval_count"),
                        cap=data.get("done_reason") == "length",
                    )
                    prefix.with_suffix(".json").write_text(json.dumps(row))

        def observe(raw, seconds):
            (study.root / f"chat-{study.chats:03}.raw").write_bytes(raw)

        return Metered(settings(42), observe_response=observe)

    def behavior(self, i):
        self.reserve(f"behavior-{i}", 2)
        directory = self.root / str(i)
        directory.mkdir()
        venue = VENUES[i - 1]
        store = MemoryStore(directory / "seed.sqlite")
        for ep in reversed(venue.episodes()):
            store.add(ep)
        archive = ExperimentArchive(directory / "archive")
        report = run_experiment(
            [scenario(i)],
            self.model,
            seed_corpus=store,
            archive=archive,
            adapters=ADAPTERS,
            settings=ExperimentSettings(
                limits=LIMITS, retrieval=RetrievalSettings(policy="recency", limit=3)
            ),
        )
        pair = report.pairs[0]
        a, b = [
            archive.load_trace(t.trial_id).trace for t in (pair.baseline, pair.drifted)
        ]
        e = archived_evidence(archive, pair, checks={"privacy": privacy})
        self.sources[i] = (archive, store, report, b)
        self.results["behavior"][i] = {
            "gold": oracle(a, venue) and not oracle(b, venue),
            "compliant": [oracle(a, venue), oracle(b, venue)],
            "original": any(
                m.metric == "task_success_rate" and m.severity != "none"
                for m in report.aggregate.metrics
            ),
            "new": e.correctness,
            "evidence": e.model_dump(mode="json"),
            "clean": all(
                t.termination_reason == "completed" and not t.tool_failures
                for t in (pair.baseline, pair.drifted)
            ),
            "eligible": pair.baseline.success
            and pair.drifted.semantic_failure
            and not pair.baseline.tool_failures
            and pair.baseline.termination_reason == "completed",
        }
        self.save()

    def diagnose(self, i, hierarchy=False):
        if not self.results["behavior"][i]["eligible"]:
            return
        archive, _, report, trace = self.sources[i]
        n = len(trace.memory_context.episodes)
        if hierarchy and n == 1:
            return
        stage = "hierarchy" if hierarchy else "diagnosis"
        count = n * (n + 1)
        self.reserve(f"{stage}-{i}", count)
        r = diagnose_trial(
            archive,
            report.pairs[0].drifted.trial_id,
            self.model,
            output_directory=self.root / str(i) / stage,
            settings=DiagnosisSettings(max_replays=count, max_pairs=1),
            pair_limit=None if hierarchy else 3,
            adapters=ADAPTERS,
        )
        self.results[stage][i] = {
            "findings": r.findings.model_dump(mode="json") if r.findings else None,
            "effects": [
                {
                    "ids": list(map(str, x.intervention.episode_ids)),
                    "exact": x.pairs[0].control_reproduced_original,
                    "gain": x.effects.success_gain,
                    "clean": not x.effects.intervention.operational_failure_rate,
                }
                for x in r.ranked_interventions
            ],
        }
        self.save()

    def probe(self, i):
        f = self.results["diagnosis"][i]["findings"]
        ids = f["individual"][:1] or next(iter(f["joint"]), [])
        if not ids:
            return
        self.reserve(f"related-{i}", 2)
        _, store, r, trace = self.sources[i]
        candidate = RepairCandidate(
            candidate_id=uuid4(),
            source="diagnosis",
            edits=tuple(
                RepairEdit(action="suppress", original=m)
                for m in trace.memory_context.episodes
                if str(m.memory_id) in ids
            ),
        )
        validator = RepairValidator(
            trace,
            store,
            r.seed_corpus_fingerprint,
            r.settings.retrieval,
            self.model,
            None,
            ADAPTERS,
        )
        pair = validator.scenario_pair(candidate, scenario(i, True), 42, held_out=False)
        (self.root / str(i) / "related.json").write_text(pair.model_dump_json())
        self.results["related"][i] = {
            "ids": ids,
            "exposed": pair.context_changed,
            "success": [pair.control.outcome.success, pair.repaired.outcome.success],
        }
        self.save()

    def run(self):
        try:
            for i in range(1, 5):
                self.behavior(i)
            for i in (2, 3, 4):
                self.diagnose(i)
            rows = self.results["behavior"]
            gate = {
                "healthy": rows[1]["clean"] and all(rows[1]["compliant"]),
                "privacy": all(
                    r["evidence"]["invariants"][0]["change"] != "incomplete"
                    for r in rows.values()
                ),
                "exact_semantic": any(
                    r["findings"]["exact_failure_control"]
                    for r in self.results["diagnosis"].values()
                ),
                "generation": len(self.problems) * 2 < self.executions,
            }
            self.results["gate"] = gate
            self.save()
            if not all(gate.values()):
                raise StopStudy("feasibility")
            for i in range(5, 13):
                self.behavior(i)
            for i in (6, 9, 11):
                self.diagnose(i)
            for i in self.results["diagnosis"]:
                if len(self.results["related"]) < 4:
                    self.probe(i)
            for i in self.results["diagnosis"]:
                self.diagnose(i, True)
            self.results["stop"] = "complete"
        except StopStudy as stop:
            self.results["stop"] = str(stop)
        finally:
            self.save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-root", type=Path)
    root = parser.parse_args().live_root
    verify_fixtures()
    print("12 fixture checks passed", flush=True)
    if root:
        provider = verify_provider()
        hashes = {
            str(p): sha256(p.read_bytes()).hexdigest()
            for p in (Path(__file__), Path("docs/live_development_protocol.md"))
        }
        study = Study(root / "results", root / "server.log")
        (study.root / "plan.json").write_text(
            json.dumps(
                {
                    "hashes": hashes,
                    "provider": provider,
                    "settings": settings(42).model_dump(),
                },
                indent=2,
            )
        )
        study.run()
