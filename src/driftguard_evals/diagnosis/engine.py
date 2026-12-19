"""Budgeted hierarchical diagnosis driven only by observed execution evidence."""

import re
from collections import deque
from collections.abc import Mapping, Sequence
from itertools import combinations, islice
from os import link
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID, uuid4

from driftguard_evals.adapters import EnvironmentAdapter, resolve_adapter
from driftguard_evals.diagnosis.evidence import (
    AllocationDecision,
    DiagnosisReason,
    DiagnosisReport,
    DiagnosisSettings,
    EpisodeEvidence,
    Intervention,
    InterventionEvidence,
    RemovalFindings,
    ReplayCost,
    ReplayExecution,
    ReplayPair,
    ReplayReference,
    estimate_effects,
)
from driftguard_evals.diagnosis.replay import (
    EnvironmentReplay,
    ReplayCache,
    ReplayModelFactory,
    apply_intervention,
)
from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.store import MemoryStore
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ToolMessage


def _select_candidates(
    trace: ExecutionTrace, context: MemoryContext, settings: DiagnosisSettings
) -> tuple[UUID, ...]:
    if len(context.episodes) <= settings.exhaustive_limit:
        return tuple(episode.memory_id for episode in context.episodes)
    evidence = [trace.task.instruction]
    for message in trace.messages:
        if isinstance(message, AssistantMessage):
            evidence.extend(call.model_dump_json() for call in message.tool_calls)
        if isinstance(message, ToolMessage) and not message.result.success:
            evidence.append(message.result.error.model_dump_json())
    observed = set(re.findall(r"\w+", " ".join(evidence).casefold()))
    prioritized = sorted(
        context.episodes,
        key=lambda episode: len(
            observed.intersection(re.findall(r"\w+", episode.content.casefold()))
        ),
        reverse=True,
    )
    return tuple(
        episode.memory_id for episode in prioritized[: settings.max_candidates]
    )


def _same_execution(original: ExecutionTrace, replay: ExecutionTrace) -> bool:
    return (
        original.messages == replay.messages
        and original.outcome == replay.outcome
        and original.termination_reason == replay.termination_reason
        and original.final_snapshot.fingerprint == replay.final_snapshot.fingerprint
    )


def _save(report: DiagnosisReport, directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temporary:
        path = Path(temporary) / "report.json"
        path.write_text(report.model_dump_json(), encoding="utf-8")
        link(path, directory / f"{report.diagnosis_id}.json")


def diagnosis_blocker(
    trace: ExecutionTrace | None, *, supports_removal: bool = True
) -> DiagnosisReason | None:
    """Preflight imported traces before attempting direct memory intervention."""
    if trace is None or trace.initial_snapshot is None or trace.final_snapshot is None:
        return "missing_snapshots"
    if trace.termination_reason in {
        "model_connection_error",
        "model_request_error",
        "invalid_model_response",
    }:
        return "generation_failure"
    if trace.outcome.success:
        return "successful_source"
    if trace.termination_reason != "completed" or any(
        isinstance(m, ToolMessage) and not m.result.success for m in trace.messages
    ):
        return "operational_failure"
    if (
        not supports_removal
        or not trace.memory_context
        or not trace.memory_context.episodes
    ):
        return "unsupported_intervention"
    return None


def _consistent(
    result: InterventionEvidence, records: dict[UUID, ReplayExecution], success: bool
) -> bool:
    return bool(result.pairs) and all(
        pair.control_reproduced_original
        and not records[pair.control.replay_id].metrics.success
        and not records[pair.control.replay_id].metrics.operational_failure
        and not records[pair.intervention.replay_id].metrics.operational_failure
        and records[pair.intervention.replay_id].metrics.success == success
        for pair in result.pairs
    )


def _replay_cost(
    references: list[tuple[ReplayReference, bool]],
    records: dict[UUID, ReplayExecution],
    singleton: int,
    excluded: int,
) -> ReplayCost:
    """Count actual calls only for cache misses, including aborted controls."""
    fresh = [
        records[ref.replay_id].trace.model_calls
        for ref, _ in references
        if not ref.cache_hit
    ]
    logical = sum(not control for _, control in references)
    return ReplayCost(
        logical_evaluations=logical,
        replay_slots=len(references),
        agent_executions=len(fresh),
        model_requests=None if None in fresh else sum(fresh),
        cache_hits=len(references) - len(fresh),
        reused_controls=sum(ref.cache_hit and control for ref, control in references),
        singleton_evaluations=singleton,
        pairwise_evaluations=logical - singleton,
        budget_exclusions=excluded,
    )


def diagnose_trial(
    archive: ExperimentArchive,
    trial_id: UUID,
    model_factory: ReplayModelFactory,
    *,
    output_directory: Path,
    settings: DiagnosisSettings | None = None,
    interventions: Sequence[Intervention] = (),
    pair_limit: int | None = None,
    independent_units: Mapping[int, str] | None = None,
    deterministic_model_key: str | None = None,
    cache: ReplayCache | None = None,
    adapters: Mapping[str, EnvironmentAdapter] | None = None,
) -> DiagnosisReport:
    """Diagnose a failed drifted trial using direct interventions on supplied context.

    Omit pair_limit for the original hierarchy. Zero selects singleton removals.
    A positive cap adds pairs after fixed min_pairs rounds per singleton.
    """
    config = settings or DiagnosisSettings()
    bounded = pair_limit is not None
    if bounded and (type(pair_limit) is not int or pair_limit < 0 or interventions):
        raise ValueError("Use a nonnegative pair_limit without explicit interventions.")
    artifact = archive.load_trace(trial_id)
    if artifact is None:
        raise KeyError(trial_id)
    experiment_id = artifact.trial.experiment_id
    experiment = archive.get_report(experiment_id)
    if (
        experiment is None
        or artifact.trial.arm != "drifted"
        or artifact.trace.outcome.success
        or not any(pair.drifted == artifact.trial for pair in experiment.pairs)
    ):
        raise ValueError(
            "Select a failed drifted trial from an archived regression experiment."
        )
    source = artifact.trace
    context = source.memory_context or MemoryContext(policy="memoryless")
    episodes = archive.load_seed_corpus(experiment_id)
    # Rebuild insertion order in a temporary corpus. Direct replays consume only the
    # captured context, so omitted episodes cannot be filled from this corpus.
    with TemporaryDirectory(prefix="driftguard-diagnosis-") as temporary:
        store = MemoryStore(Path(temporary) / "seed.sqlite")
        for episode in reversed(episodes):
            store.add(episode)
        if any(store.get(episode.memory_id) != episode for episode in context.episodes):
            raise ValueError("Traced memory context differs from the archived corpus.")

    key = (
        deterministic_model_key.strip() if deterministic_model_key is not None else None
    )
    if key == "" or (cache is not None and key is None):
        raise ValueError(
            "A deterministic model identity is required to enable replay caching."
        )
    units = {index: unit.strip() for index, unit in (independent_units or {}).items()}
    if (
        any(index < 1 or index > config.max_pairs for index in units)
        or not all(units.values())
        or len(set(units.values())) != len(units)
    ):
        raise ValueError(
            "Independent units must uniquely identify configured replay rounds."
        )
    if key is not None and units:
        raise ValueError("Deterministic replay cannot declare independent units.")
    reasons: list[DiagnosisReason] = []
    blocker = diagnosis_blocker(source) if bounded else None
    if blocker is None:
        try:
            adapter = resolve_adapter(
                source.initial_snapshot.environment_type, adapters
            )
        except ValueError:
            if not bounded:
                raise
            blocker = "unsupported_intervention"
    if blocker:
        reasons.append(blocker)
    replay = (
        None
        if blocker
        else EnvironmentReplay(
            source,
            experiment.seed_corpus_fingerprint,
            model_factory,
            key,
            cache if cache is not None else {},
            adapter,
        )
    )
    replay_records: dict[UUID, ReplayExecution] = {}
    decisions: list[AllocationDecision] = []
    results: dict[str, InterventionEvidence] = {}
    contexts: dict[str, MemoryContext] = {}
    queue: deque[Intervention] = deque()
    remaining = config.max_replays
    budget_limited = False
    references: list[tuple[ReplayReference, bool]] = []
    singleton = 0
    exact_control = False
    excluded = 0
    capped = 0
    candidates = _select_candidates(source, context, config)
    exhaustive = len(context.episodes) <= config.exhaustive_limit
    episode_order = tuple(episode.memory_id for episode in context.episodes)
    original_seed = source.model_settings.get("seed", artifact.trial.seed)
    if type(original_seed) is not int:
        raise ValueError("The archived replay seed must be an integer.")

    def enqueue(intervention: Intervention) -> None:
        if intervention.kind == "remove":
            targets = set(intervention.episode_ids)
            if not targets <= set(episode_order):
                raise ValueError("Intervention targets must be supplied episodes.")
            intervention = Intervention(
                kind="remove",
                episode_ids=tuple(i for i in episode_order if i in targets),
            )
        identifier = intervention.model_dump_json()
        if identifier not in contexts:
            contexts[identifier] = apply_intervention(context, intervention)
            queue.append(intervention)

    for spec in interventions:
        enqueue(spec)
    if bounded:
        candidates = () if blocker else candidates[: config.max_candidates]
    elif candidates:
        enqueue(Intervention(kind="remove", episode_ids=candidates))
    if bounded or exhaustive:
        for candidate in candidates:
            enqueue(Intervention(kind="remove", episode_ids=(candidate,)))

    def allocate(
        spec: Intervention, count: int, action: Literal["pilot", "extend"]
    ) -> InterventionEvidence | None:
        nonlocal remaining, exact_control, singleton
        assert replay is not None
        identifier = spec.model_dump_json()
        previous = results.get(identifier)
        pairs = list(previous.pairs) if previous else []
        for _ in range(count):
            index = len(pairs) + 1
            seed = original_seed if key is not None else original_seed + index - 1
            control_ref, control, control_scripted = replay.execute(
                source.memory_context, seed
            )
            remaining -= 1
            references.append((control_ref, True))
            replay_records[control.replay_id] = control
            matched = _same_execution(source, control.trace)
            if bounded and not matched:
                reason = diagnosis_blocker(control.trace)
                reasons.append(
                    "non_reproducing_failure"
                    if reason == "successful_source"
                    else "generation_failure"
                    if reason == "generation_failure"
                    else "replay_mismatch"
                )
                return None
            exact_control |= matched
            treated_ref, treated, treated_scripted = replay.execute(
                contexts[identifier], seed
            )
            remaining -= 1
            references.append((treated_ref, False))
            singleton += int(len(spec.episode_ids) == 1)
            if bounded and treated.metrics.operational_failure:
                reasons.append(
                    "generation_failure"
                    if diagnosis_blocker(treated.trace) == "generation_failure"
                    else "operational_failure"
                )
            replay_records[treated.replay_id] = treated
            pairs.append(
                ReplayPair(
                    seed=seed,
                    control=control_ref,
                    intervention=treated_ref,
                    independent_unit=(
                        units.get(index)
                        if not (key or control_scripted or treated_scripted)
                        else None
                    ),
                    control_reproduced_original=matched,
                )
            )
        effect = estimate_effects(tuple(pairs), replay_records, config)
        result = InterventionEvidence(
            intervention=spec, pairs=tuple(pairs), effects=effect
        )
        results[identifier] = result
        decisions.append(
            AllocationDecision(
                intervention=spec,
                action=action,
                paired_trials=len(pairs),
                score=effect.composite_score,
            )
        )
        return result

    # Finish singleton pilots before selecting joint contrasts. Never materialize
    # the quadratic set of pairs, even when the caller requests a large limit.
    plan_pairs = bool(pair_limit) and not blocker
    while queue or plan_pairs:
        if not queue:
            assert pair_limit is not None
            plan_pairs = False
            failed = [
                r.intervention.episode_ids[0]
                for r in results.values()
                if _consistent(r, replay_records, False)
            ]
            total = len(failed) * (len(failed) - 1) // 2
            planned = min(total, pair_limit)
            capped = total - planned
            available = min(planned, remaining // (2 * config.min_pairs))
            excluded += planned - available
            budget_limited |= available < planned
            for ids in islice(combinations(failed, 2), available):
                enqueue(Intervention(kind="remove", episode_ids=ids))
            if not queue:
                break
        spec = queue.popleft()
        if remaining < config.min_pairs * 2:
            budget_limited = True
            excluded += 1
            decisions.append(
                AllocationDecision(
                    intervention=spec, action="skip_budget", paired_trials=0
                )
            )
            continue
        result = allocate(spec, config.min_pairs, "pilot")
        if result is None:
            break
        if bounded:
            continue
        if spec.kind != "remove" or len(spec.episode_ids) == 1:
            continue
        split = exhaustive or result.effects.composite_score >= config.split_score
        decisions.append(
            AllocationDecision(
                intervention=spec,
                action="split" if split else "prune",
                paired_trials=len(result.pairs),
                score=result.effects.composite_score,
            )
        )
        if split:
            # Preserve observed candidate priority when choosing the hierarchy.
            order = tuple(dict.fromkeys((*candidates, *episode_order)))
            group = tuple(i for i in order if i in spec.episode_ids)
            middle = len(group) // 2
            for child in (group[:middle], group[middle:]):
                enqueue(Intervention(kind="remove", episode_ids=child))

    while key is None and not bounded:
        eligible = [
            result
            for result in results.values()
            if len(result.pairs) < config.max_pairs
            and result.effects.success_gain >= 0
            and result.effects.composite_score >= config.continue_score
            and (
                result.effects.success_gain_interval is None
                or result.effects.success_gain_interval[0] <= 0
            )
        ]
        if not eligible:
            break
        if remaining < 2:
            budget_limited = True
            break
        best = max(
            eligible,
            key=lambda result: (
                result.effects.success_gain,
                result.effects.composite_score,
                -len(result.pairs),
            ),
        )
        allocate(best.intervention, 1, "extend")

    ranked = tuple(
        sorted(
            results.values(),
            key=lambda item: (item.effects.success_gain, item.effects.composite_score),
            reverse=True,
        )
    )
    ranked_episodes = {}
    single_removals = set()
    for result in ranked:
        if len(result.intervention.episode_ids) != 1:
            continue
        (episode_id,) = result.intervention.episode_ids
        if result.intervention.kind == "remove":
            single_removals.add(episode_id)
        ranked_episodes.setdefault(
            episode_id,
            EpisodeEvidence(
                episode_id=episode_id,
                single_intervention_rank=len(ranked_episodes) + 1,
                success_gain=result.effects.success_gain,
                composite_score=result.effects.composite_score,
                intervention=result.intervention,
            ),
        )
    findings = None
    if pair_limit is not None:
        supported = [
            r.intervention.episode_ids
            for r in ranked
            if _consistent(r, replay_records, True)
        ]
        individual = tuple(ids[0] for ids in supported if len(ids) == 1)
        joint = tuple(ids for ids in supported if len(ids) == 2)
        if individual:
            reasons.append("supported_individual")
        if joint:
            reasons.append("supported_joint")
        if budget_limited:
            reasons.append("insufficient_budget")
        if capped:
            reasons.append("pair_limit")
        if not supported:
            reasons.append("unsupported_attribution")
        findings = RemovalFindings(
            pair_limit=pair_limit,
            reasons=tuple(dict.fromkeys(reasons)),
            exact_failure_control=exact_control,
            individual=individual,
            joint=joint,
            excluded_by_cap=capped,
            cost=_replay_cost(references, replay_records, singleton, excluded),
        )
    report = DiagnosisReport(
        diagnosis_id=uuid4(),
        findings=findings,
        experiment_id=experiment_id,
        original_trial_id=trial_id,
        seed_corpus_fingerprint=experiment.seed_corpus_fingerprint,
        settings=config,
        deterministic_model_key=key,
        candidate_ids=candidates,
        unexplored_ids=tuple(i for i in episode_order if i not in single_removals),
        decisions=tuple(decisions),
        ranked_interventions=ranked,
        ranked_episodes=tuple(ranked_episodes.values()),
        replays=tuple(replay_records.values()),
        stopping_reason=(
            "inconclusive"
            if blocker
            or any(
                r in reasons
                for r in (
                    "non_reproducing_failure",
                    "replay_mismatch",
                    "generation_failure",
                    "operational_failure",
                )
            )
            else "budget_exhausted"
            if budget_limited
            else "allocation_complete"
            if candidates
            else "no_candidates"
        ),
    )
    _save(report, output_directory)
    return report
