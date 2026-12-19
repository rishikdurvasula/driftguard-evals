"""Construct grouped examples from Phase 5/6 matched pairs, without grader features."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from math import log, sqrt
from random import Random
from uuid import UUID

from driftguard_evals.diagnosis.evidence import DiagnosisReport
from driftguard_evals.memory.retrieval import Embedder
from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.repair.engine import export_training_evidence
from driftguard_evals.repair.records import RepairReport, TrainingEvidence
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.tracing.snapshots import state_fingerprint
from driftguard_evals.trust.features import features_for_context
from driftguard_evals.trust.records import (
    EvidenceProvenance,
    TrustDataset,
    TrustExample,
)


def build_dataset(
    rows: Iterable[TrainingEvidence],
    control_traces: Mapping[UUID, ExecutionTrace],
    corpus_orders: Mapping[UUID, tuple[UUID, ...]],
    task_families: Mapping[str, str],
    *,
    intervention_families: Mapping[UUID, str] | None = None,
    embedder: Embedder | None = None,
    seed: int = 42,
) -> TrustDataset:
    rows = tuple(sorted(rows, key=lambda row: row.model_dump_json()))
    if any(not task_families.get(row.task_id, "").strip() for row in rows):
        raise ValueError("Every evidence task requires an explicit task family.")
    task_families = {task: family.strip() for task, family in task_families.items()}
    reserved = {
        task_families[row.task_id] for row in rows if row.partition == "evaluation_only"
    }
    parents: dict[str, str] = {}

    def root(key: str) -> str:
        parents.setdefault(key, key)
        while parents[key] != key:
            parents[key] = parents[parents[key]]
            key = parents[key]
        return key

    groups = defaultdict(list)
    group_features = {}
    group_task = {}
    group_anchor = {}
    duplicate_pairs = set()
    audit = []
    feature_cache = {}
    for row in rows:
        family = task_families[row.task_id]
        reason = "eligible"
        if row.partition == "evaluation_only" or family in reserved:
            reason = "reserved_holdout"
        trace = (
            control_traces.get(row.control_trace_id) if reason == "eligible" else None
        )
        if reason == "eligible":
            if trace is None or trace.memory_context is None:
                raise ValueError(
                    "Exploratory evidence is missing its supplied control context."
                )
            if (
                trace.initial_snapshot.snapshot_id != row.control_trace_id
                or trace.task.task_id != row.task_id
                or trace.initial_snapshot.behavior_version != row.behavior_version
                or trace.outcome.success != row.control.success
            ):
                raise ValueError("Control trace and evidence metadata differ.")
            supplied = {
                episode.memory_id: episode for episode in trace.memory_context.episodes
            }
            if not row.episode_ids or not set(row.episode_ids) <= supplied.keys():
                raise ValueError(
                    "Evidence targets were not in the supplied control context."
                )
            keys = [
                f"task:{family}",
                f"diagnosis:{row.diagnosis_id}",
                *(f"episode:{item}" for item in row.episode_ids),
                *(
                    f"text:{state_fingerprint({'content': supplied[item].content.casefold()})}"
                    for item in row.episode_ids
                ),
            ]
            if intervention_families and row.diagnosis_id in intervention_families:
                keys.append(f"intervention:{intervention_families[row.diagnosis_id]}")
            anchor = keys[0]
            for key in keys[1:]:
                a, b = root(anchor), root(key)
                if a != b:
                    parents[max(a, b)] = min(a, b)
            dedup = (
                row.control_trace_id,
                row.intervention_trace_id,
                row.episode_ids,
            )
            if len(row.episode_ids) != 1:
                reason = "group_only"
            elif dedup in duplicate_pairs or row.cache_hit:
                reason = "cached_or_duplicate"
            elif trace.termination_reason != "completed" or (
                row.intervention.operational_failure
                and row.intervention.tool_failures == 0
            ):
                reason = "incomplete_execution"
            elif not row.context_changed:
                reason = "no_context_change"
            elif row.control_reproduced_original is False:
                reason = "control_mismatch"
            elif row.action not in {"remove", "suppress", "replace"}:
                reason = "unsupported_action"
            if not row.cache_hit:
                duplicate_pairs.add(dedup)
        provenance = EvidenceProvenance(
            diagnosis_id=row.diagnosis_id,
            control_id=row.control_trace_id,
            intervention_id=row.intervention_trace_id,
            task_id=row.task_id,
            stage=row.stage,
            action=row.action,
            episode_ids=row.episode_ids,
            control_success=row.control.success if trace is not None else None,
            intervention_success=row.intervention.success
            if trace is not None
            else None,
            independent_unit=(
                row.independent_unit
                if trace is not None
                and trace.model_settings.get("provider") != "scripted"
                else None
            ),
            usable=reason == "eligible",
            reason=reason,
        )
        audit.append(provenance)
        if trace is None or trace.memory_context is None or len(row.episode_ids) != 1:
            continue
        if reason in {"cached_or_duplicate", "control_mismatch"}:
            continue
        (target,) = row.episode_ids
        episodes = trace.memory_context.episodes
        if row.control_trace_id not in feature_cache:
            feature_cache[row.control_trace_id] = dict(
                zip(
                    (episode.memory_id for episode in episodes),
                    features_for_context(
                        trace.task.instruction,
                        episodes,
                        trace.tools,
                        row.behavior_version,
                        corpus_orders.get(row.experiment_id, ()),
                        embedder,
                    ),
                    strict=True,
                )
            )
        features = feature_cache[row.control_trace_id][target]
        context_key = state_fingerprint(
            {
                "trial": str(row.original_trial_id),
                "task": row.task_id,
                "behavior": row.behavior_version,
                "episode": str(target),
                "context": [episode.model_dump(mode="json") for episode in episodes],
                "features": features.model_dump(mode="json"),
            }
        )
        groups[context_key].append(provenance)
        group_features[context_key] = (target, features)
        group_task[context_key], group_anchor[context_key] = family, anchor

    by_group = defaultdict(list)
    for key in sorted(groups):
        linked = root(group_anchor[key])
        group_id = state_fingerprint({"group": linked})
        target, features = group_features[key]
        by_group[group_id].append(
            _example(group_id, group_task[key], target, features, groups[key])
        )

    group_ids = sorted(by_group)
    Random(seed).shuffle(group_ids)
    count = len(group_ids)
    n_val = max(1, count // 5) if count >= 2 else 0
    n_test = max(1, count // 5) if count >= 3 else 0
    cutoff = count - n_val - n_test

    def entries(ids: list[str]) -> tuple[TrustExample, ...]:
        return tuple(example for group_id in ids for example in by_group[group_id])

    return TrustDataset(
        split_seed=seed,
        embedding_settings=embedder.settings() if embedder else None,
        train=entries(group_ids[:cutoff]),
        validation=entries(group_ids[cutoff : cutoff + n_val]),
        test=entries(group_ids[cutoff + n_val :]),
        audit=tuple(audit),
    )


def _example(group_id, task_family, episode_id, features, rows):
    eligible = [item for item in rows if item.usable]
    units = {}
    seen_units = set()
    observed_traces = set()
    observations = {}
    actions = set()
    effects = []
    count = 0
    for item in rows:
        if item.control_success is not None:
            observations[item.control_id] = int(item.control_success)
    for item in eligible:
        if item.independent_unit is not None:
            if item.independent_unit in seen_units:
                continue
            seen_units.add(item.independent_unit)
        assert (
            item.control_success is not None and item.intervention_success is not None
        )
        count += 1
        delta = int(item.control_success) - int(item.intervention_success)
        if (
            item.independent_unit is not None
            and not {item.control_id, item.intervention_id} & observed_traces
        ):
            units[item.independent_unit] = delta
            observed_traces.update((item.control_id, item.intervention_id))
        if delta == 0:
            continue
        effects.append(delta)
        if item.action == "replace":
            if delta < 0:
                actions.add("revalidate")
        else:
            actions.add("reuse" if delta > 0 else "suppress")
    utility = sum(effects) / count if effects and len(set(effects)) == 1 else None
    action = next(iter(actions)) if utility is not None and len(actions) == 1 else None
    confidence = (
        min(1.0, 0.35 + 0.10 * len(units)) * abs(utility)
        if utility is not None
        else 0.0
    )
    interval = None
    if len(units) >= 8:
        mean = sum(units.values()) / len(units)
        margin = sqrt(2 * -log(0.025) / len(units))
        interval = (max(-1.0, mean - margin), min(1.0, mean + margin))
    return TrustExample(
        group=group_id,
        task_family=task_family,
        episode_id=episode_id,
        features=features,
        utility=utility,
        action=action,
        weight=confidence,
        observed_success=sum(observations.values()) / len(observations)
        if observations
        else None,
        independent_pairs=len(units),
        utility_interval=interval,
        evidence=tuple(rows),
    )


def dataset_from_reports(
    reports: Iterable[tuple[RepairReport, DiagnosisReport]],
    archive: ExperimentArchive | Callable[[UUID], ExperimentArchive],
    task_families: Mapping[str, str],
    *,
    intervention_families: Mapping[UUID, str] | None = None,
    embedder: Embedder | None = None,
    seed: int = 42,
) -> TrustDataset:
    rows = []
    traces = {}
    orders = {}
    for repair, diagnosis in reports:
        rows.extend(export_training_evidence(repair, diagnosis))
        for replay in diagnosis.replays:
            traces[replay.trace.initial_snapshot.snapshot_id] = replay.trace
        for pair in repair.validation:
            if pair.stage != "held_out":
                traces[pair.control.initial_snapshot.snapshot_id] = pair.control
        if repair.experiment_id not in orders:
            source_archive = (
                archive(repair.experiment_id) if callable(archive) else archive
            )
            orders[repair.experiment_id] = tuple(
                episode.memory_id
                for episode in source_archive.load_seed_corpus(repair.experiment_id)
            )
    return build_dataset(
        rows,
        traces,
        orders,
        task_families,
        intervention_families=intervention_families,
        embedder=embedder,
        seed=seed,
    )
