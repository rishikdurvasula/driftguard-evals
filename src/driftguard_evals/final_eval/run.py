"""Protocol v1 orchestration over the existing simulator, replay and repair APIs."""

import json
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from pydantic import TypeAdapter

from driftguard_evals.adapters import resolve_adapter, run_scenario
from driftguard_evals.diagnosis.engine import diagnose_trial
from driftguard_evals.diagnosis.evidence import DiagnosisSettings
from driftguard_evals.experiments.config import builtin_registry
from driftguard_evals.memory.retrieval import (
    EmbeddingError,
    MemoryRetriever,
    RetrievalSettings,
)
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import (
    ExperimentReport,
    ExperimentSettings,
    MatchedPair,
    TrialArtifact,
    compare,
    summarize_trial,
)
from driftguard_evals.repair.generation import _facts
from driftguard_evals.repair.validation import RepairValidator
from driftguard_evals.runtime.model import AgentModel
from driftguard_evals.tracing.snapshots import state_fingerprint
from driftguard_evals.trust.policy import TrustPolicy

from .assurance import assess_repair, check_rollback
from .inputs import STRATA, Opaque, Oracle, load_bundle, select_behavior
from .runtime import LIMITS, Budget, settings, verify_provider
from .scoring import category, score, tool_error
from .scripted import load_script

ARMS = ("recency", "retry", "memoryless", "similarity", "lookup", "contract_rules")
ADAPTERS = builtin_registry().environments
RETRIEVAL = RetrievalSettings(policy="recency")
SETTINGS = ExperimentSettings(limits=LIMITS, retrieval=RETRIEVAL)


def write(path: Path, value: object) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, sort_keys=True, indent=2, allow_nan=False).encode()
    with path.open("xb") as stream:
        stream.write(payload)
    return sha256(payload).hexdigest()


def corpus(root, episodes):
    store = MemoryStore(root)
    for episode in reversed(episodes):
        store.add(episode)
    return store


def trial(trace, secs, key, tag, seed):
    return TrialArtifact(
        trace=trace,
        trial=summarize_trial(
            trace,
            experiment_id=key,
            trial_id=uuid5(key, f"{seed}:{tag}"),
            repetition=seed - 41,
            seed=seed,
            arm="baseline" if tag == "anchor" else "drifted",
            latency_seconds=secs,
        ),
    )


def lookup(scenario, name, adapter):
    tools = adapter.environment(
        scenario.starting_state, scenario.drifted_profile
    ).list_tools()
    tool = next((item for item in tools if item.name == name), None)
    if tool is None:
        raise ValueError("Sealed lookup tool is not exposed by the active contract.")
    fields = tool.parameters.get("required", [])
    return scenario.model_copy(
        update={
            "instruction": (
                f"{scenario.instruction}\n\nPublic contract for {tool.name}\n"
                f"{tool.description}\nRequired arguments:\n" + "\n".join(fields)
            )
        }
    )


def validate_replacement(spec, trace):
    if spec is None:
        return ()
    if (
        spec.kind != "replace"
        or spec.replacement is None
        or spec.replacement.content
        not in {fact.text for fact in _facts(trace).values()}
    ):
        raise ValueError(
            "Prespecified diagnosis replacement has no verified canonical contract fact."
        )
    return (spec,)


def run_final(
    bundle: Path,
    digest: str,
    output: Path,
    *,
    scripted_model: Callable[[str, int], AgentModel] | None = None,
    scripted_embedder=None,
    scripted: bool = False,
    budget_attempts: int = 900,
    server_log: Path | None = None,
):
    seal, catalog, repairs, grades = load_bundle(
        bundle, digest, scripted=scripted or scripted_model is not None
    )
    if scripted:
        scripted_model = scripted_model or load_script(seal.scripts.read(bundle))
    if scripted_model is not None and scripted_embedder is None:
        scripted_embedder = builtin_registry().embedders["token_fixture"]({})
    if scripted_model is None and (
        budget_attempts != 900 or scripted_embedder is not None
    ):
        raise ValueError("Live protocol settings cannot be overridden.")
    behavior = select_behavior(catalog)
    scenarios = {g.group_id: g.case.bind(grades[g.case.scenario_id]) for g in behavior}
    # Validate public bindings before spending inference.
    for group in behavior:
        scenario = scenarios[group.group_id]
        adapter = resolve_adapter(scenario.environment, ADAPTERS)
        lookup(scenario, group.tool, adapter)
        for profile in (scenario.baseline_profile, scenario.drifted_profile):
            adapter.environment(scenario.starting_state, profile)

    if scripted_model is None and (server_log is None or not server_log.is_file()):
        raise ValueError(
            "Live evaluation requires the log of the dedicated Ollama server."
        )
    if scripted_model is not None and server_log is not None:
        raise ValueError("Scripted evaluation does not use an Ollama server log.")
    provider = verify_provider() if scripted_model is None else {"scripted": True}
    provider["frozen_chat_settings"] = [
        settings(seed).model_dump(mode="json") for seed in (42, 43)
    ]
    output.mkdir(parents=True, exist_ok=False)
    write(
        output / "inputs.json",
        {
            "seal_sha256": digest,
            "seal": seal.model_dump(mode="json"),
            "provider": provider,
        },
    )
    budget = Budget(output, max_attempts=budget_attempts, server_log=server_log)

    def model(label, seed):
        return budget.model(
            label, seed, scripted_model(label, seed) if scripted_model else None
        )

    def execute(scenario, label, seed, store, arm, *, drifted=True):
        with TemporaryDirectory(dir=output) as folder:
            isolated = store.clone(Path(folder) / "corpus.sqlite")
            return execute_isolated(
                scenario, label, seed, isolated, arm, drifted=drifted
            )

    def execute_isolated(scenario, label, seed, store, arm, *, drifted):
        start = perf_counter()
        retrieval = RetrievalSettings(
            policy={"memoryless": "memoryless", "similarity": "similarity"}.get(
                arm, "recency"
            )
        )
        retriever = MemoryRetriever(
            store,
            retrieval,
            embedder=budget.embedder(label, scripted_embedder)
            if arm == "similarity"
            else None,
        )
        if arm == "lookup":
            scenario = lookup(
                scenario,
                next(
                    g.tool
                    for g in behavior
                    if g.case.scenario_id == scenario.scenario_id
                ),
                resolve_adapter(scenario.environment, ADAPTERS),
            )
            budget.append(
                {"kind": "lookup", "arm": label, "seconds": perf_counter() - start}
            )
        try:
            context = retriever.retrieve(scenario.instruction)
        except EmbeddingError as error:
            write(
                output / "traces" / f"{label}.json",
                {"error": str(error), "category": "embedding_failure"},
            )
            return None
        trace = run_scenario(
            scenario,
            model(label, seed),
            drifted=drifted,
            adapters=ADAPTERS,
            fixed_memory=context,
            trust_recency_order=tuple(e.memory_id for e in store.list()),
            limits=LIMITS,
            trust_policy=TrustPolicy(name="contract_rules")
            if arm == "contract_rules"
            else None,
        )
        elapsed = perf_counter() - start
        write(output / "traces" / f"{label}.json", trace.model_dump(mode="json"))
        responses = [
            event.get("reply", {})
            for event in budget.events
            if event["arm"] == label and event["kind"] == "chat-end"
        ]
        responses = [response for response in responses if isinstance(response, dict)]
        budget.append(
            {
                "kind": "execution",
                "arm": label,
                "seconds": elapsed,
                "category": category(trace),
                "tool_error": tool_error(trace),
                "evaluator_success": trace.outcome.success,
                "context_shift": next(
                    (r["context_shift"] for r in responses if r.get("context_shift")),
                    None,
                ),
                "first_reported_prompt_tokens": next(
                    (
                        r["prompt_eval_count"]
                        for r in responses
                        if "prompt_eval_count" in r
                    ),
                    None,
                ),
                "episodes": [str(e.memory_id) for e in trace.memory_context.episodes]
                if trace.memory_context
                else [],
                "rendered_characters": len(trace.memory_context.rendered_context)
                if trace.memory_context
                else 0,
            }
        )
        return trace, elapsed

    behavior_runs = {}
    diagnoses = {}
    repair_runs = {}
    coverage = {}
    archived = {}
    block_index = 0
    for group in behavior:
        folder = output / "behavior" / group.group_id
        folder.mkdir(parents=True)
        store = corpus(folder / "corpus.sqlite", group.memories)
        key = uuid5(NAMESPACE_URL, f"{digest}/{group.group_id}")
        pairs, artifacts = [], []
        for seed in (42, 43):
            prefix = f"{group.group_id}-{seed}"
            coverage[prefix] = "budget_excluded"
            if budget.reserve(7):
                coverage[prefix] = "started"
                order = (
                    ARMS[block_index % len(ARMS) :] + ARMS[: block_index % len(ARMS)]
                )
                write(folder / f"order-{seed}.json", ("anchor", *order))
                runs = {}
                for arm in ("anchor", *order):
                    runs[arm] = execute(
                        scenarios[group.group_id],
                        f"behavior-{prefix}-{arm}",
                        seed,
                        store,
                        arm,
                        drifted=arm != "anchor",
                    )
                    if budget.interrupted:
                        break
                complete = (
                    len(runs) == 7 and all(runs.values()) and not budget.interrupted
                )
                coverage[prefix] = "complete" if complete else "incomplete"
                behavior_runs[(group.group_id, seed)] = runs
                if complete:
                    left = trial(*runs["anchor"], key, "anchor", seed)
                    right = trial(*runs["recency"], key, "recency", seed)
                    if (
                        len(
                            {
                                trace.initial_snapshot.fingerprint
                                for trace, _ in runs.values()
                            }
                        )
                        != 1
                    ):
                        raise ValueError("Group arms have unequal initial states.")
                    pairs.append(MatchedPair(baseline=left.trial, drifted=right.trial))
                    artifacts.extend((left, right))
            block_index += 1
        if pairs:
            archive = ExperimentArchive(folder / "archive")
            comparison = compare(
                tuple(pairs),
                SETTINGS.detection,
                alpha=0.05,
                task_id=group.case.scenario_id,
            )
            archive.save(
                ExperimentReport(
                    experiment_id=key,
                    settings=SETTINGS,
                    seed_corpus_fingerprint=state_fingerprint(
                        {
                            "episodes": [
                                e.model_dump(mode="json") for e in group.memories
                            ]
                        }
                    ),
                    pairs=tuple(pairs),
                    aggregate=comparison,
                    tasks=(comparison,),
                    severity=comparison.severity,
                ),
                tuple(artifacts),
                group.memories,
            )
            archived[group.group_id] = (
                archive,
                next((p.drifted for p in pairs if p.drifted.seed == 42), None),
                comparison,
            )

    for group in behavior:
        if not group.diagnose:
            continue
        label = f"diagnosis-{group.group_id}"
        coverage[label] = "ineligible"
        archive, source, _ = archived.get(group.group_id, (None, None, None))
        if source is None or source.success:
            continue
        coverage[label] = "budget_excluded"
        if not budget.reserve(8):
            continue
        coverage[label] = "started"
        trace = archive.load_trace(source.trial_id).trace
        started = perf_counter()
        result = diagnose_trial(
            archive,
            source.trial_id,
            lambda _, seed, label=label: model(label, seed),
            output_directory=output / "diagnosis" / group.group_id,
            settings=DiagnosisSettings(max_candidates=3, max_replays=8, max_pairs=1),
            interventions=validate_replacement(group.replacement, trace),
            adapters=ADAPTERS,
        )
        coverage[label] = "incomplete" if budget.interrupted else "complete"
        diagnoses[group.group_id] = result
        budget.append(
            {"kind": "block", "arm": label, "seconds": perf_counter() - started}
        )

    for family in sorted(repairs, key=lambda family: family.group_id):
        label = f"repair-{family.group_id}"
        coverage[label] = "ineligible"
        if not family.candidates:
            repair_runs[family.group_id] = {
                "decision": "unattempted",
                "reason": "No frozen candidate.",
            }
            continue
        coverage[label] = "budget_excluded"
        if not budget.reserve(10):
            repair_runs[family.group_id] = {
                "decision": "unattempted",
                "reason": "Budget closed before family.",
            }
            continue
        coverage[label] = "started"
        started = perf_counter()
        folder = output / "repair" / family.group_id
        folder.mkdir(parents=True)
        store = corpus(folder / "corpus.sqlite", family.memories)
        source_scenario = family.source.bind(grades[family.source.scenario_id])
        source_trace, seconds = execute(
            source_scenario, label + "-source", 42, store, "recency"
        )
        if budget.interrupted:
            coverage[label] = "incomplete"
            repair_runs[family.group_id] = {
                "decision": "unattempted",
                "reason": "Budget interrupted source.",
            }
            continue
        source = trial(
            source_trace, seconds, uuid5(NAMESPACE_URL, digest + label), "recency", 42
        )
        validator = RepairValidator(
            source_trace,
            store,
            state_fingerprint(
                {"episodes": [e.model_dump(mode="json") for e in family.memories]}
            ),
            RETRIEVAL,
            lambda _, seed, label=label: model(label, seed),
            None,
            ADAPTERS,
        )
        if any(
            edit.replacement is not None
            and edit.action == "replace"
            and edit.replacement.content
            not in {fact.text for fact in _facts(source_trace).values()}
            for candidate in family.candidates
            for edit in candidate.edits
        ):
            raise ValueError(
                "Frozen repair replacement lacks a verified canonical contract fact."
            )

        def publish(name, data, folder=folder):
            digest = write(folder / f"{name}.json", data)
            if name == "screen-seal":
                write(folder / "screen-digest.json", {"sha256": digest})

        result = assess_repair(
            family,
            bundle,
            validator,
            family.related.bind(grades[family.related.scenario_id]),
            source,
            publish,
            uuid5(source.trial.experiment_id, "frozen-repair"),
            interrupted=lambda: budget.interrupted,
        )
        row = {
            "decision": result.decision,
            "reasons": result.reasons,
            "validation": result.model_dump(mode="json")["validation"],
        }
        if budget.interrupted:
            row["decision"] = "unattempted"
        elif result.decision == "accepted":
            row["rollback"] = check_rollback(result, validator, folder)
        repair_runs[family.group_id] = row
        budget.append(
            {"kind": "block", "arm": label, "seconds": perf_counter() - started}
        )
        coverage[label] = "incomplete" if budget.interrupted else "complete"

    write(output / "coverage.json", coverage)
    budget.archive_server_log()
    # Seal execution artifacts before releasing implicated episode IDs or detection labels.
    manifest = {
        str(p.relative_to(output)): sha256(p.read_bytes()).hexdigest()
        for p in sorted(output.rglob("*"))
        if p.is_file()
    }
    write(output / "unscored-seal.json", manifest)
    oracle = TypeAdapter(dict[Opaque, Oracle]).validate_json(seal.oracle.read(bundle))
    if not set(oracle) <= {group.group_id for group in catalog.behavior}:
        raise ValueError("Oracle has an unknown behavioral group.")
    report = score(
        behavior,
        behavior_runs,
        archived,
        diagnoses,
        repair_runs,
        coverage,
        oracle,
        budget,
    )
    report["input_kind"] = seal.kind
    report["coverage"]["strata"] = {
        domain: {
            stratum: {
                "target": target,
                "selected": sum(
                    g.case.environment == domain and g.stratum == stratum
                    for g in behavior
                ),
            }
            for stratum, target in STRATA.items()
        }
        for domain in ("payments", "inventory")
    }
    score_digest = write(output / "scorecard.json", report)
    write(
        output / "result-seal.json",
        {
            "scorecard.json": score_digest,
            "unscored-seal.json": sha256(
                (output / "unscored-seal.json").read_bytes()
            ).hexdigest(),
        },
    )
    return report
