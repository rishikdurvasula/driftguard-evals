"""Pure inspection of validated historical data."""

from collections import Counter, defaultdict
from itertools import zip_longest

from driftguard_evals.references import encode
from driftguard_evals.regression.evidence import align_operations
from driftguard_evals.tracing.portable import END, START, Coverage, Trace


def lifecycle(trace: Trace):
    return resolve_calls(trace.events)


def resolve_calls(events):
    groups = defaultdict(list)
    for event in events:
        if event.channel == "tools" and event.call_id:
            groups[event.actor, event.call_id].append(event)
    rows = []
    for group in groups.values():
        requests = [e for e in group if e.kind == "request"]
        dispatched = [e for e in group if e.kind == "dispatch"]
        ends = [e for e in group if e.kind in END]
        status = ends[0].kind if ends else "unresolved"
        if (
            len(requests) != 1
            or group[0].kind != "request"
            or len(ends) > 1
            or len(dispatched) > 1
            or (ends and group[-1] != ends[0])
            or (dispatched and status in ("rejected", "skipped"))
        ):
            status = "ambiguous"
        rows.append(
            {
                "requests": [r.seq for r in requests],
                "status": status,
                "dispatched": bool(dispatched),
                "response": ends[0].seq
                if len(ends) == 1 and status != "ambiguous"
                else None,
            }
        )
    return rows


def playback(trace: Trace):
    return {
        "mode": "historical_playback",
        "exit_code": 0,
        "trace": trace.model_dump(mode="json"),
        "lifecycle": lifecycle(trace),
    }


def _operations(trace, actor, comparable):
    by_seq = {i: row for row in lifecycle(trace) for i in row["requests"]}
    events = []
    for event in trace.events:
        if event.actor != actor or event.kind not in START:
            continue
        row = by_seq.get(event.seq)
        result = None
        if row:
            end = trace.events[row["response"] - 1] if row["response"] else None
            result = [
                row["status"],
                row["dispatched"],
                end.token if end and comparable else None,
                end.changed if end else None,
            ]
        events.append(
            (
                (event.name, event.token if comparable else ""),
                encode(result).decode(),
            )
        )
    return events


def _sequence(trace, channels, comparable):
    slots = {}
    for e in trace.events:
        if e.channel not in channels:
            continue
        ref = None
        if e.call_id:
            ref = slots.setdefault((e.actor, e.call_id), len(slots))
        yield (
            (
                e.kind,
                e.actor,
                e.name,
                ref,
                e.changed,
                e.token if comparable else None,
                e.members if comparable else None,
            ),
            e.seq,
        )


def diff_traces(a: Trace, b: Trace):
    for field in (
        "suite",
        "case",
        "trial",
        "evaluator_revision",
        "required_invariants",
        "require_operations",
    ):
        if getattr(a, field) != getattr(b, field):
            raise ValueError(f"Incompatible {field}. Compare matched executions.")
    comparable = a.key_id == b.key_id
    if comparable and a.task != b.task:
        raise ValueError("Incompatible task fingerprint.")
    missing = set(a.incomplete + b.incomplete)
    if not comparable:
        missing.add("different_keys_task_unverified")
    channels = set()
    unavailable = []
    for ch in Coverage.model_fields:
        levels = (getattr(a.coverage, ch), getattr(b.coverage, ch))
        if "partial" in levels:
            missing.add(ch)
        if "unavailable" in levels:
            unavailable.append(ch)
        else:
            channels.add(ch)
    if a.require_operations and "tools" in unavailable:
        missing.add("tools")
    operations = {}
    if "tools" in channels:
        for actor in ("assistant", "user"):
            left, right = (_operations(t, actor, comparable) for t in (a, b))
            # Bound quadratic matching for adversarial repeated sequences.
            if left != right and len(left) * len(right) > 4000000:
                missing.add("alignment_budget")
                continue
            operations[actor] = align_operations(left, right).model_dump(mode="json")
    changes = []
    first = None
    for x, y in zip_longest(
        _sequence(a, channels, comparable), _sequence(b, channels, comparable)
    ):
        if (x and x[0]) != (y and y[0]):
            first = {
                "reference": x[1] if x else None,
                "candidate": y[1] if y else None,
                "reference_kind": x[0][0] if x else None,
                "candidate_kind": y[0][0] if y else None,
            }
            break
    for ch in sorted(channels):
        left, right = ([v for v, _ in _sequence(t, {ch}, comparable)] for t in (a, b))
        if left != right:
            changes.append(ch)
        if ch == "memory" and comparable:
            for l, r in zip(left, right, strict=False):
                if l[-1] != r[-1]:
                    changes.append(
                        "memory_order"
                        if Counter(l[-1]) == Counter(r[-1])
                        else "memory_membership_or_count"
                    )
    for field, left, right in (
        ("provider", a.provider, b.provider),
        ("model_configuration", a.model_config_digest, b.model_config_digest),
    ):
        if left != right:
            if None in (left, right) or (
                field == "model_configuration" and not comparable
            ):
                unavailable.append(field)
            else:
                changes.append(field)
    if a.termination != b.termination:
        changes.append("termination")
    transitions = {}
    regression = False
    for name in sorted(
        set(a.invariants) | set(b.invariants) | set(a.required_invariants)
    ):
        old, new = a.invariants.get(name), b.invariants.get(name)
        if None in (old, new):
            missing.add("invariant." + name)
        if old != new:
            transitions[name] = [old, new]
        regression |= old is True and new is False
    if a.passed is None or b.passed is None:
        missing.add("verdict")
    elif a.passed != b.passed:
        changes.append("outcome")
    if transitions:
        changes.append("invariants")
    regression = comparable and (regression or (a.passed is True and b.passed is False))
    lifecycles = [lifecycle(t) for t in (a, b)]
    if any(
        row["status"] in ("unresolved", "ambiguous")
        for rows in lifecycles
        for row in rows
    ):
        unavailable.append("operation_association")
        if a.require_operations:
            missing.add("operation_association")
    failures = [
        t.termination for t in (a, b) if t.termination not in ("returned", "completed")
    ]
    event_difference = first is not None and any(
        ch in changes for ch in ("model", "memory", "tools", "state")
    )
    if first is None and changes:
        first = {"field": changes[0]}
    return {
        "schema_version": 1,
        "suite": a.suite,
        "case": a.case,
        "revisions": [a.agent_revision, b.agent_revision],
        "reference": a.passed,
        "candidate": b.passed,
        "regression": regression,
        "behavioral_difference": event_difference,
        "first_difference": first,
        "operations": operations,
        "changes": sorted(set(changes)),
        "lifecycles": lifecycles,
        "invariants": transitions,
        "terminations": [a.termination, b.termination],
        "operational_failures": failures,
        "incomplete": sorted(missing),
        "unavailable": unavailable,
        "comparable_keys": comparable,
        "exit_code": 3 if missing or failures else int(regression),
    }


def render(report):
    labels = {True: "PASS", False: "FAIL", None: "UNSCORED"}
    if "trace" in report:
        t = report["trace"]
        lines = [
            f"Historical playback · {t['suite']}/{t['case']} · recorded {labels[t['passed']]} · {t['termination']}"
        ]
        for e in t["events"]:
            lines.append(f"{e['seq']} {e['actor']} {e['kind']} {e['name'] or ''}")
        for row in report["lifecycle"]:
            lines.append(f"  requests {row['requests']} → {row['status']}")
        lines.extend(f"{k} {v}" for k, v in t["coverage"].items() if v != "observed")
        lines.extend(t["incomplete"])
        if t["invariants"]:
            lines.append(f"Invariants {t['invariants']}")
        if t["passed"] is None:
            lines.append("Execution unscored")
    else:
        lines = [
            f"{report['suite']}/{report['case']}  {labels[report['reference']]} → {labels[report['candidate']]}  regression={report['regression']}"
        ]
        if report["first_difference"]:
            lines.append(f"First observable difference {report['first_difference']}")
        for actor, ops in report["operations"].items():
            lines.extend(f"{actor} {c['kind']} {c['tool']}" for c in ops["changes"])
            if ops["ambiguous_alignment"]:
                lines.append("Repeated operations make alignment ambiguous")
        for key in (
            "changes",
            "invariants",
            "operational_failures",
            "incomplete",
            "unavailable",
        ):
            if report[key]:
                lines.append(f"{key} {report[key]}")
        if report["lifecycles"][0] != report["lifecycles"][1]:
            for side, rows in zip(
                ("reference", "candidate"), report["lifecycles"], strict=True
            ):
                for row in rows:
                    lines.append(
                        f"  {side} requests {row['requests']} → {row['status']}"
                    )
        lines.append("Causality unestablished")
    return "\n".join(lines + [f"exit {report['exit_code']}"])
