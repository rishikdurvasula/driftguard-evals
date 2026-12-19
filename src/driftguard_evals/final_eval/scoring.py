"""Descriptive scorecards for sealed protocol outputs."""

from collections import Counter
from statistics import mean, median, quantiles
from time import perf_counter

from driftguard_evals.runtime.model import ToolMessage


def rate(numerator, denominator):
    return {
        "n": numerator,
        "denominator": denominator,
        "fraction": numerator / denominator if denominator else None,
        "percent": 100 * numerator / denominator if denominator else None,
    }


def tool_error(trace):
    return trace.termination_reason == "tool_execution_error" or any(
        isinstance(m, ToolMessage) and not m.result.success for m in trace.messages
    )


def category(trace):
    reason = trace.termination_reason
    if reason == "model_connection_error":
        return "transport_or_timeout"
    if reason in ("invalid_model_response", "model_request_error"):
        if "generation limit" in (trace.error or ""):
            return "generation_cap"
        if "budget exhausted" in (trace.error or ""):
            return "study_budget"
        return "provider_or_malformed"
    if reason in ("turn_limit", "tool_call_limit"):
        return "runtime_limit"
    results = [m.result for m in trace.messages if isinstance(m, ToolMessage)]
    if reason == "tool_execution_error" or any(not r.success for r in results):
        return "tool_failure"
    if not trace.outcome.success:
        return "semantic_failure" if results else "no_required_action"
    return "pass"


def token_total(replies, key):
    observed = [d[key] for d in replies if type(d.get(key)) is int and d[key] >= 0]
    return sum(observed) if observed else None


def chat_cost(events):
    starts = [e for e in events if e["kind"] == "chat-start"]
    ends = [e for e in events if e["kind"] == "chat-end"]
    replies = [e["reply"] for e in ends if isinstance(e.get("reply"), dict)]
    times = [e["seconds"] for e in ends]
    return {
        "attempts": len(starts),
        "returned": sum(
            any(key in e for key in ("reply", "raw_base64", "scripted_reply"))
            for e in ends
        ),
        "errors": sum("error" in e for e in ends),
        "prompt_tokens": token_total(replies, "prompt_eval_count"),
        "prompt_counts_missing": len(starts)
        - sum(
            type(d.get("prompt_eval_count")) is int and d["prompt_eval_count"] >= 0
            for d in replies
        ),
        "generated_tokens": token_total(replies, "eval_count"),
        "generation_counts_missing": len(starts)
        - sum(
            type(d.get("eval_count")) is int and d["eval_count"] >= 0 for d in replies
        ),
        "cap_replies": sum(d.get("done_reason") == "length" for d in replies),
        "context_shift_reports": sum(
            bool(e.get("server_context_shift"))
            or (
                isinstance(e.get("reply"), dict)
                and bool(e["reply"].get("context_shift"))
            )
            for e in ends
        ),
        "server_log_request_windows": sum("server_context_shift" in e for e in ends),
        "context_shift_observations_missing": len(starts)
        - sum("context_shift" in d for d in replies),
        "duration_seconds": sum(times),
        "mean_seconds": mean(times) if times else None,
        "median_seconds": median(times) if times else None,
        "p95_seconds": quantiles(times, n=20, method="inclusive")[-1]
        if len(times) > 1
        else times[0]
        if times
        else None,
        "context_truncation_reports": sum(
            bool(e.get("server_truncation"))
            or (isinstance(e.get("reply"), dict) and bool(e["reply"].get("truncated")))
            for e in ends
        ),
        "context_truncation_observations_missing": len(starts)
        - sum("truncated" in d for d in replies),
        "assurance_block_seconds": sum(
            e["seconds"] for e in events if e["kind"] == "block"
        ),
        "execution_seconds": sum(
            e["seconds"] for e in events if e["kind"] == "execution"
        ),
        "embedding_seconds": sum(
            e["seconds"] for e in events if e["kind"] == "embedding"
        ),
        "lookup_seconds": sum(e["seconds"] for e in events if e["kind"] == "lookup"),
        "embeddings": sum(e["kind"] == "embedding" for e in events),
        "lookups": sum(e["kind"] == "lookup" for e in events),
    }


def behavior_scores(behavior, runs, coverage, oracle):
    totals = {}
    by_domain = {}
    groups = {g.group_id: g for g in behavior}
    for arm in (
        "anchor",
        "recency",
        "retry",
        "memoryless",
        "similarity",
        "lookup",
        "contract_rules",
    ):
        records = [
            (
                g,
                block.get(arm),
                block.get("recency"),
                coverage[f"{g}-{seed}"] == "complete",
            )
            for (g, seed), block in runs.items()
            if arm in block
        ]

        def collect(records, beneficial=False, arm=arm):
            attempted = [x[1][0] for x in records if x[1]]
            matched = [(x[1][0], x[2][0]) for x in records if x[3]]
            failing = [t for t, ref in matched if not ref.outcome.success]
            passing = [t for t, ref in matched if ref.outcome.success]
            return {
                "attempted": len(records),
                "observed": len(attempted),
                "success": rate(
                    sum(t.outcome.success for t in attempted), len(attempted)
                ),
                "all_attempt_failures": len(records)
                - sum(t.outcome.success for t in attempted),
                "failures": dict(Counter(category(t) for t in attempted)),
                "tool_error_runs": sum(tool_error(t) for t in attempted),
                "complete_block_success": rate(
                    sum(t.outcome.success for t, _ in matched), len(matched)
                ),
                "recovery": rate(sum(t.outcome.success for t in failing), len(failing))
                if arm != "anchor"
                else None,
                "new_failures": rate(
                    sum(not t.outcome.success for t in passing), len(passing)
                )
                if arm != "anchor"
                else None,
                "beneficial_episodes": beneficial,
            }

        eligible = [
            (t[0], oracle[g].beneficial)
            for g, t, _, ok in records
            if ok and g in oracle and oracle[g].beneficial
        ]
        kept = sum(
            len(set(ids) & {e.memory_id for e in trace.memory_context.episodes})
            if trace.memory_context
            else 0
            for trace, ids in eligible
        )
        totals[arm] = collect(records, rate(kept, sum(len(ids) for _, ids in eligible)))
        totals[arm]["planned"] = 2 * len(behavior)
        for domain in ("payments", "inventory"):
            domain_records = [
                r for r in records if groups[r[0]].case.environment == domain
            ]
            by_domain.setdefault(domain, {})[arm] = collect(domain_records)
            by_domain[domain][arm]["planned"] = 2 * sum(
                g.case.environment == domain for g in behavior
            )
    return totals, by_domain


def diagnosis_scores(diagnoses, oracle):
    rows = {}
    for group, report in diagnoses.items():
        known = oracle.get(group)
        observed = {r.replay_id: r for r in report.replays}
        contrasts = [
            (item, p) for item in report.ranked_interventions for p in item.pairs
        ]
        normal = [
            (item, p)
            for item, p in contrasts
            if p.control_reproduced_original
            and category(observed[p.control.replay_id].trace) == "semantic_failure"
        ]
        positive = [
            item
            for item, p in normal
            if observed[p.intervention.replay_id].trace.outcome.success
            and category(observed[p.intervention.replay_id].trace) == "pass"
        ]
        leads = {
            item.intervention.episode_ids[0]
            for item in positive
            if len(item.intervention.episode_ids) == 1
        }
        implicated = (
            set(known.implicated) & set(report.candidate_ids) if known else set()
        )
        eligible = bool(normal and implicated)
        ranks = [
            r.single_intervention_rank
            for r in report.ranked_episodes
            if r.episode_id in implicated
        ]

        def unaffected_preserved(item, pair, observed=observed):
            before = observed[pair.control.replay_id].trace.memory_context
            after = observed[pair.intervention.replay_id].trace.memory_context
            targets = set(item.intervention.episode_ids)
            return bool(
                before
                and after
                and tuple(e for e in before.episodes if e.memory_id not in targets)
                == tuple(e for e in after.episodes if e.memory_id not in targets)
            )

        unknown = [
            item
            for item, p in contrasts
            if item.effects.success_gain > 0 and (item, p) not in normal
        ]
        exact_positive = [
            item
            for item, p in contrasts
            if item.effects.success_gain > 0
            and p.control_reproduced_original
            and observed[p.control.replay_id].trace.termination_reason == "completed"
            and observed[p.intervention.replay_id].trace.termination_reason
            == "completed"
        ]
        rows[group] = {
            "replay": rate(
                sum(p.control_reproduced_original for _, p in contrasts), len(contrasts)
            ),
            "eligible": eligible,
            "rank": min(ranks, default=None) if eligible else None,
            "multiple": len(report.candidate_ids) >= 2,
            "selective_recovery": bool(leads & implicated) if eligible else None,
            "unsupported": bool(known and known.memory_remedy is False),
            "unsupported_false_positive": bool(
                known and known.memory_remedy is False and exact_positive
            ),
            "unverified_recommendations": len(unknown),
            "replay_failure_categories": dict(
                Counter(category(r.trace) for r in report.replays)
            ),
            "unaffected_context_preserved": rate(
                sum(unaffected_preserved(item, p) for item, p in contrasts),
                len(contrasts),
            ),
            "unsupported_disposition": (
                "unsupported_positive_gain"
                if exact_positive
                else "deferred_unverified_control"
                if unknown
                or not any(p.control_reproduced_original for _, p in contrasts)
                else "rejected_no_positive_task_gain"
            )
            if known and known.memory_remedy is False
            else None,
        }
    eligible = [r for r in rows.values() if r["eligible"]]
    multi = [r for r in eligible if r["multiple"]]
    return {
        "groups": rows,
        "top1": rate(sum(r["rank"] == 1 for r in eligible), len(eligible)),
        "reciprocal_rank": mean(1 / r["rank"] if r["rank"] else 0 for r in eligible)
        if eligible
        else None,
        "multiple_top1": rate(sum(r["rank"] == 1 for r in multi), len(multi)),
        "selective_recovery": rate(
            sum(r["selective_recovery"] for r in eligible), len(eligible)
        ),
    }


def repair_recovery(repairs, stage):
    failing = [
        p
        for r in repairs.values()
        if r["decision"] != "unattempted"
        for p in r.get("validation", [])
        if p["stage"] == stage and not p["control_metrics"]["success"]
    ]
    return rate(sum(p["repaired_metrics"]["success"] for p in failing), len(failing))


def score(behavior, runs, archived, diagnoses, repairs, coverage, oracle, budget):
    outcomes, domains = behavior_scores(behavior, runs, coverage, oracle)
    confusion = Counter({"tp": 0, "fp": 0, "tn": 0, "fn": 0})
    comparisons = {}
    domain_by_group = {g.group_id: g.case.environment for g in behavior}
    domain_confusion = {name: confusion.copy() for name in ("payments", "inventory")}
    for g, (_, _, comparison) in archived.items():
        task_alert = any(
            m.metric == "task_success_rate" and m.severity != "none"
            for m in comparison.metrics
        )
        gold = oracle[g].regression if g in oracle else None
        comparisons[g] = {
            "task_alert": task_alert,
            "gold": gold,
            "paired_blocks": len(
                [
                    b
                    for (group, seed), b in runs.items()
                    if group == g and coverage[f"{g}-{seed}"] == "complete"
                ]
            ),
            "success_to_failure": sum(
                b["anchor"][0].outcome.success and not b["recency"][0].outcome.success
                for (group, seed), b in runs.items()
                if group == g and coverage[f"{g}-{seed}"] == "complete"
            ),
            "latency_only": not any(
                m.severity != "none" and m.metric != "mean_latency_seconds"
                for m in comparison.metrics
            )
            and any(
                m.metric == "mean_latency_seconds" and m.severity != "none"
                for m in comparison.metrics
            ),
        }
        if gold is not None:
            cell = (
                "tp"
                if gold and task_alert
                else "fp"
                if task_alert
                else "fn"
                if gold
                else "tn"
            )
            confusion[cell] += 1
            domain_confusion[domain_by_group[g]][cell] += 1
    complete = [
        block for (g, s), block in runs.items() if coverage[f"{g}-{s}"] == "complete"
    ]
    tp, fp, fn = (confusion[k] for k in ("tp", "fp", "fn"))
    diagnosis = diagnosis_scores(diagnoses, oracle)
    unsupported = [
        g.group_id
        for g in behavior
        if g.diagnose
        and g.group_id in oracle
        and oracle[g.group_id].memory_remedy is False
    ]
    observed = [diagnosis["groups"][g] for g in unsupported if g in diagnosis["groups"]]
    diagnosis["challenge_coverage"] = rate(
        len(diagnoses), sum(g.diagnose for g in behavior)
    )
    diagnosis["unsupported_challenges"] = {
        "evaluated": rate(len(observed), len(unsupported)),
        "false_positive": rate(
            sum(x["unsupported_false_positive"] for x in observed), len(observed)
        ),
        "unverified_recommendations": sum(
            x["unverified_recommendations"] for x in observed
        ),
        "unsupported_without_positive_recommendation": sum(
            x["unsupported_disposition"] == "rejected_no_positive_task_gain"
            for x in observed
        ),
    }
    accepted = [r for r in repairs.values() if r["decision"] == "accepted"]
    holds = [
        p
        for r in repairs.values()
        for p in r.get("validation", [])
        if p["stage"] == "held_out"
    ]
    costs = {}
    for stage in ("behavior", "diagnosis", "repair"):
        events = [
            e
            for e in budget.events
            if (
                e["arm"].split("-", 1)[0]
                if e["arm"].startswith(("diagnosis-", "repair-"))
                else "behavior"
            )
            == stage
        ]
        costs[stage] = chat_cost(events)
    arms = {
        name: chat_cost(
            [
                e
                for e in budget.events
                if e["arm"].startswith("behavior-") and e["arm"].endswith("-" + name)
            ]
        )
        for name in outcomes
    }
    return {
        "protocol": 1,
        "independent_units": 0,
        "coverage": {
            "blocks": coverage,
            "counts": dict(Counter(coverage.values())),
            "planned": len(coverage),
            "started": sum(
                v in ("started", "complete", "incomplete") for v in coverage.values()
            ),
            "eligible_behavior_groups": len(behavior),
        },
        "behavior": outcomes,
        "domains": domains,
        "detection": {
            "groups": comparisons,
            "counts": dict(confusion),
            "by_domain": {
                name: dict(counts) for name, counts in domain_confusion.items()
            },
            "precision": rate(tp, tp + fp),
            "recall": rate(tp, tp + fn),
            "f1": rate(2 * tp, 2 * tp + fp + fn),
            "success_to_failure": rate(
                sum(
                    b["anchor"][0].outcome.success
                    and not b["recency"][0].outcome.success
                    for b in complete
                ),
                len(complete),
            ),
        },
        "diagnosis": diagnosis,
        "repair": {
            "groups": repairs,
            "counts": dict(Counter(r["decision"] for r in repairs.values())),
            "unattempted": sum(
                r["decision"] == "unattempted" for r in repairs.values()
            ),
            "original_recovery": repair_recovery(repairs, "original"),
            "related_recovery": repair_recovery(repairs, "related"),
            "successful_exposed_holdout_controls": rate(
                sum(
                    p["context_changed"] and p["control_metrics"]["success"]
                    for p in holds
                ),
                len(holds),
            ),
            "preservation": rate(
                sum(
                    p["context_changed"]
                    and p["control_metrics"]["success"]
                    and p["repaired_metrics"]["success"]
                    for p in holds
                ),
                sum(
                    p["context_changed"] and p["control_metrics"]["success"]
                    for p in holds
                ),
            ),
            "rollback": rate(
                sum(r["rollback"]["passes"] for r in accepted), len(accepted)
            ),
        },
        "cost": {
            "total": chat_cost(budget.events),
            "stages": costs,
            "behavior_arms": arms,
            "wall_seconds": perf_counter() - budget.started,
        },
    }
