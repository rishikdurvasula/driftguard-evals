"""Optional pair-level evidence. Positions refer to executed calls, starting at one."""

from collections import Counter, deque
from collections.abc import Callable, Mapping
from difflib import SequenceMatcher
from itertools import zip_longest
from typing import Literal
from uuid import UUID

from driftguard_evals.regression.archive import ExperimentArchive
from driftguard_evals.regression.reports import (
    DetectionSettings,
    MatchedPair,
    MetricComparison,
    compare,
    summarize_trial,
)
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ToolMessage
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, ToolCall, ToolResult
from driftguard_evals.tracing.snapshots import canonical_json


class InvariantResult(DriftGuardModel):
    status: Literal["passed", "violated", "unavailable"]
    reason: NonEmptyStr


Checks = Mapping[str, Callable[[ExecutionTrace], InvariantResult]]


class Requirement(DriftGuardModel):
    name: NonEmptyStr
    baseline: InvariantResult
    candidate: InvariantResult
    change: Literal["new", "existing", "resolved", "preserved", "incomplete"]


def _check(
    check: Callable[[ExecutionTrace], InvariantResult], trace: ExecutionTrace
) -> InvariantResult:
    try:
        result = check(trace.model_copy(deep=True))
        if isinstance(result, InvariantResult):
            return InvariantResult.model_validate(result.model_dump())
        return InvariantResult(
            status="unavailable", reason="Check returned no valid result."
        )
    except Exception as exc:  # noqa: BLE001 - isolate third-party check failures
        return InvariantResult(
            status="unavailable", reason=f"Check raised {type(exc).__name__}."
        )


def _requirements(
    before: ExecutionTrace, after: ExecutionTrace, checks: Checks
) -> tuple[Requirement, ...]:
    transitions = {
        ("passed", "passed"): "preserved",
        ("passed", "violated"): "new",
        ("violated", "violated"): "existing",
        ("violated", "passed"): "resolved",
    }
    results = []
    for name, check in checks.items():
        left, right = _check(check, before), _check(check, after)
        results.append(
            Requirement(
                name=name,
                baseline=left,
                candidate=right,
                change=transitions.get((left.status, right.status), "incomplete"),
            )
        )
    return tuple(results)


class CallChange(DriftGuardModel):
    kind: Literal["added", "removed", "reordered", "arguments", "result"]
    tool: str
    baseline_step: int | None
    candidate_step: int | None


class Behavior(DriftGuardModel):
    first_divergence: int | None
    ambiguous_alignment: bool
    changes: tuple[CallChange, ...]


def _executed(trace: ExecutionTrace) -> list[tuple[ToolCall, ToolResult]]:
    pending: deque[ToolCall] = deque()
    steps = []
    for message in trace.messages:
        if isinstance(message, AssistantMessage):
            pending = deque(message.tool_calls)
        elif isinstance(message, ToolMessage):
            if not pending or pending[0].name != message.tool_name:
                raise ValueError("Tool result has no matching ordered call.")
            steps.append((pending.popleft(), message.result))
    return steps


def compare_behavior(before: ExecutionTrace, after: ExecutionTrace) -> Behavior:
    left, right = _executed(before), _executed(after)

    def events(steps):
        return [
            (
                (call.name, canonical_json(call.arguments)),
                canonical_json(result.model_dump(mode="json")),
            )
            for call, result in steps
        ]

    return align_operations(events(left), events(right))


OperationEvent = tuple[tuple[str, str], str]


def align_operations(
    original: list[OperationEvent], candidate: list[OperationEvent]
) -> Behavior:
    """Align canonical ((name, arguments), result) observations in participant order."""
    first = next(
        (i for i, (x, y) in enumerate(zip_longest(original, candidate), 1) if x != y),
        None,
    )
    if first is None:
        return Behavior(first_divergence=None, ambiguous_alignment=False, changes=())
    a, b = [key for key, _ in original], [key for key, _ in candidate]
    matches = {}
    moved = set()
    for i, j, size in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for offset in range(size):
            matches[i + offset] = j + offset
    # Repeated names can make a single argument edit look like a move.
    # Prefer positional pairing when it retains as many exact anchors.
    if [name for name, _ in a] == [name for name, _ in b] and sum(
        x == y for x, y in zip(a, b, strict=True)
    ) == sum((Counter(a) & Counter(b)).values()):
        matches = {i: i for i in range(len(a))}
    remaining = set(range(len(b))) - set(matches.values())
    # Identical repetitions cannot be assigned stable identities across runs.
    ambiguous = len(set(a)) < len(a) or len(set(b)) < len(b)
    unmatched_names = Counter(key[0] for i, key in enumerate(a) if i not in matches)
    # Prefer exact moves before pairing same-name calls with edited arguments.
    for exact in (True, False):
        for i, key in enumerate(a):
            if i in matches:
                continue
            choices = [
                j
                for j in sorted(remaining)
                if (key == b[j] if exact else key[0] == b[j][0])
            ]
            if choices:
                ambiguous |= len(choices) > 1 or (
                    not exact and unmatched_names[key[0]] > 1
                )
                matches[i] = choices[0]
                remaining.remove(choices[0])
                if exact:
                    moved.add(i)
    changes = []
    for i, (name, args) in enumerate(a):
        j = matches.get(i)
        if j is None:
            changes.append(
                CallChange(
                    kind="removed", tool=name, baseline_step=i + 1, candidate_step=None
                )
            )
            continue
        positions = {"tool": name, "baseline_step": i + 1, "candidate_step": j + 1}
        if i in moved or (
            args != b[j][1] and any((i - k) * (j - v) < 0 for k, v in matches.items())
        ):
            changes.append(CallChange(kind="reordered", **positions))
        if args != b[j][1]:
            changes.append(CallChange(kind="arguments", **positions))
        if original[i][1] != candidate[j][1]:
            changes.append(CallChange(kind="result", **positions))
    for j in sorted(remaining):
        changes.append(
            CallChange(
                kind="added", tool=b[j][0], baseline_step=None, candidate_step=j + 1
            )
        )
    return Behavior(
        first_divergence=first, ambiguous_alignment=ambiguous, changes=tuple(changes)
    )


class PairEvidence(DriftGuardModel):
    evidence_version: Literal[1] = 1
    baseline_id: UUID
    candidate_id: UUID
    baseline_success: bool
    candidate_success: bool
    outcome: tuple[MetricComparison, ...]
    behavior: Behavior
    invariants: tuple[Requirement, ...]
    operational: tuple[MetricComparison, ...]

    @property
    def correctness(self) -> Literal["regression", "incomplete", "no_new_failure"]:
        if self.correctness_regression:
            return "regression"
        if any(r.change == "incomplete" for r in self.invariants):
            return "incomplete"
        return "no_new_failure"

    @property
    def correctness_regression(self) -> bool:
        return (self.baseline_success and not self.candidate_success) or any(
            r.change == "new" for r in self.invariants
        )


def compare_execution_evidence(
    pair: MatchedPair,
    before: ExecutionTrace,
    after: ExecutionTrace,
    *,
    checks: Checks | None = None,
    settings: DetectionSettings | None = None,
) -> PairEvidence:
    """Describe one pair. Aggregate threshold decisions remain with compare()."""
    a, b = pair.baseline, pair.drifted
    if (
        (a.arm, b.arm) != ("baseline", "drifted")
        or (a.experiment_id, a.task_id, a.seed, a.repetition)
        != (b.experiment_id, b.task_id, b.seed, b.repetition)
        or a.trial_id == b.trial_id
    ):
        raise ValueError("Expected distinct trials of the same matched task.")
    for trial, trace in ((a, before), (b, after)):
        expected = summarize_trial(
            trace,
            experiment_id=trial.experiment_id,
            trial_id=trial.trial_id,
            repetition=trial.repetition,
            seed=trial.seed,
            arm=trial.arm,
            latency_seconds=trial.latency_seconds,
        )
        if trial.model_dump(exclude={"trace_path"}) != expected.model_dump(
            exclude={"trace_path"}
        ):
            raise ValueError("Trace disagrees with trial.")
    config = settings or DetectionSettings()
    metrics = compare((pair,), config, alpha=config.alpha).metrics
    outcomes = {"task_success_rate", "semantic_failure_rate"}
    return PairEvidence(
        baseline_id=a.trial_id,
        candidate_id=b.trial_id,
        baseline_success=a.success,
        candidate_success=b.success,
        outcome=tuple(m for m in metrics if m.metric in outcomes),
        behavior=compare_behavior(before, after),
        invariants=_requirements(before, after, checks or {}),
        operational=tuple(m for m in metrics if m.metric not in outcomes),
    )


def archived_evidence(
    archive: ExperimentArchive, pair: MatchedPair, *, checks: Checks | None = None
) -> PairEvidence:
    report = archive.get_report(pair.baseline.experiment_id)
    if report is None or pair not in report.pairs:
        raise ValueError("Pair missing from archived report.")

    def load(trial):
        artifact = archive.load_trace(trial.trial_id)
        if artifact is None or artifact.trial != trial:
            raise ValueError("Missing or inconsistent trial artifact.")
        return artifact.trace

    return compare_execution_evidence(
        pair,
        load(pair.baseline),
        load(pair.drifted),
        checks=checks,
        settings=report.settings.detection,
    )
