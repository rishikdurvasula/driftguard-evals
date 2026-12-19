"""Synchronous, externally owned agents with independent grading."""

import inspect
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import Field, JsonValue, StrictBool, TypeAdapter

from driftguard_evals.observations import Operation
from driftguard_evals.references import (
    Event,
    Grade,
    Label,
    Snapshot,
    Store,
    fingerprint,
)
from driftguard_evals.regression.evidence import Behavior, align_operations
from driftguard_evals.schemas import DriftGuardModel
from driftguard_evals.tracing.recording import capture_operations, record_case


class Case(DriftGuardModel):
    id: Label
    input: JsonValue
    expected: JsonValue


class Result(DriftGuardModel):
    output: JsonValue
    operations: tuple[Operation | Label, ...] | None = None


class Verdict(DriftGuardModel):
    passed: StrictBool
    invariants: dict[Label, StrictBool] = Field(default_factory=dict)


class Suite(DriftGuardModel):
    id: Label
    cases: tuple[Case, ...] = Field(min_length=1)
    evaluator: Callable[[Case, Result], Verdict]
    evaluator_revision: Label
    required_invariants: tuple[Label, ...] = ()
    require_operations: StrictBool = False

    def model_post_init(self, context):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Duplicate case IDs.")
        if len(set(self.required_invariants)) != len(self.required_invariants):
            raise ValueError("Duplicate required invariant.")
        if inspect.iscoroutinefunction(self.evaluator):
            raise ValueError("Use a synchronous evaluator.")


class Comparison(DriftGuardModel):
    case: str
    reference: bool
    candidate: bool | None
    outcome: Literal[
        "preserved", "regression", "persistent_failure", "improvement", "unscored"
    ]
    violations: tuple[str, ...] = ()
    new_violations: tuple[str, ...] = ()
    behavior: dict[str, Behavior] | None = None
    error: str | None = None
    missing: tuple[str, ...] = ()
    diagnosis: Literal["unavailable_no_replay"] = "unavailable_no_replay"

    @property
    def regression(self) -> bool:
        return self.outcome == "regression" or bool(self.new_violations)


class Report(DriftGuardModel):
    schema_version: Literal[1] = 1
    suite: str
    baseline_digest: str
    reference_revision: str
    candidate_revision: str
    cases: tuple[Comparison, ...]
    exit_code: int

    def text(self) -> str:
        lines = [
            f"{self.suite}  {self.reference_revision} → {self.candidate_revision}  baseline {self.baseline_digest}"
        ]
        labels = {True: "PASS", False: "FAIL", None: "UNSCORED"}
        for row in self.cases:
            lines.append(
                f"{row.case}  {labels[row.reference]} → {labels[row.candidate]}  {row.outcome}"
            )
            if row.error:
                lines.append(f"  Operational error: {row.error}")
            if row.missing:
                lines.append("  Missing evidence: " + ", ".join(row.missing))
            for name in row.violations:
                lines.append(
                    f"  {'New' if name in row.new_violations else 'Existing'} invariant violation: {name}"
                )
            if row.behavior is None:
                lines.append("  Operation comparison unavailable")
            for actor, diff in (row.behavior or {}).items():
                if diff.first_divergence:
                    lines.append(
                        f"  {actor} first difference at operation {diff.first_divergence}"
                    )
                    lines.extend(f"    {c.kind} {c.tool}" for c in diff.changes)
                    if diff.ambiguous_alignment:
                        lines.append("    Repeated operations make alignment ambiguous")
        lines.append("Diagnosis unavailable (no replay state)")
        lines.append(
            f"{len(self.cases)} cases · {sum(r.regression for r in self.cases)} regressions · exit {self.exit_code}"
        )
        return "\n".join(lines)


def _check(agent, revision):
    if not callable(agent) or inspect.iscoroutinefunction(agent):
        raise ValueError("Supply a synchronous agent function.")
    TypeAdapter(Label).validate_python(revision)


def _event(key: bytes, op: Operation | str) -> Event:
    if isinstance(op, str):
        return Event(
            actor="assistant",
            name=op,
            arguments=fingerprint(key, None),
            result=fingerprint(key, None),
        )
    return Event(
        actor=op.participant,
        incomplete=op.status in ("ambiguous", "unresolved"),
        name=op.name,
        arguments=fingerprint(key, op.arguments),
        result=fingerprint(key, [op.status, op.error, op.response, op.state_changed]),
    )


def _sync(value):
    if inspect.isawaitable(value):
        if inspect.iscoroutine(value):
            value.close()
        raise TypeError("Awaitable result")
    return value


def _grade(
    suite: Suite, case: Case, agent: Callable, key: bytes
) -> tuple[Grade | None, str | None]:
    stage = "agent"
    try:
        value = _sync(agent(case.model_copy(deep=True).input))
        result = value if isinstance(value, Result) else Result(output=value)
        capture_operations(result.operations)
        events = (
            None
            if result.operations is None
            else tuple(_event(key, op) for op in result.operations)
        )
        stage = "evaluator"
        verdict = _sync(suite.evaluator(case.model_copy(deep=True), result))
        if not isinstance(verdict, Verdict):
            return None, "invalid_verdict"
        return Grade(
            passed=verdict.passed, invariants=verdict.invariants, events=events
        ), None
    except (Exception, SystemExit):  # noqa: BLE001 - isolate untrusted callback errors
        return None, stage + "_failure"


def _missing(suite, grade):
    names = [n for n in suite.required_invariants if n not in grade.invariants]
    if suite.require_operations and (
        grade.events is None or any(e.incomplete for e in grade.events)
    ):
        names.append("operations")
    return tuple(names)


def _manifest(suite, key):
    return {
        "suite": suite.id,
        "evaluator_revision": suite.evaluator_revision,
        "fingerprints": {
            c.id: fingerprint(key, c.model_dump(mode="json")) for c in suite.cases
        },
        "required_invariants": suite.required_invariants,
        "require_operations": suite.require_operations,
    }


def baseline(
    suite: Suite,
    agent: Callable,
    *,
    revision: str,
    approve: bool = False,
    replace: str | None = None,
    root: Path = Path(".driftguard"),
    record_dir: Path | None = None,
    trace_key: bytes | None = None,
    private_content: bool = False,
    allow_failures: bool = False,
) -> str:
    """Publish a complete approved reference. Return the digest required for replacement."""
    _check(agent, revision)
    if approve is not True:
        raise ValueError("Explicit baseline approval required. Use --approve.")
    store = Store(root, suite.id)
    with store.writer(replace) as key:
        manifest = _manifest(suite, key)
        grades = {}
        for case in suite.cases:
            grade, error = record_case(
                _grade,
                suite,
                case,
                agent,
                key,
                directory=record_dir,
                revision=revision,
                source="baseline",
                private_root=Path(root) / "private-traces" if private_content else None,
                trace_key=trace_key,
            )
            if error or _missing(suite, grade):
                raise RuntimeError(
                    f"{case.id}: {error or 'incomplete required evidence'}"
                )
            if allow_failures is not True and (
                not grade.passed or not all(grade.invariants.values())
            ):
                raise ValueError(
                    f"{case.id}: failing reference requires explicit --allow-failures."
                )
            grades[case.id] = grade
        return store.publish(
            Snapshot(**manifest, revision=revision, grades=grades, previous=replace),
            key,
        )


def _events(grade, actor):
    return [((e.name, e.arguments), e.result) for e in grade.events if e.actor == actor]


def _compare(suite, case, ref, grade, error):
    if error and grade is None:
        return Comparison(
            case=case.id,
            reference=ref.passed,
            candidate=None,
            outcome="unscored",
            error=error,
            missing=("verdict",),
        )
    missing = set(_missing(suite, grade))
    missing.update(ref.invariants.keys() - grade.invariants.keys())
    behavior = None
    if ref.events is not None and grade.events is not None:
        behavior = {
            actor: align_operations(_events(ref, actor), _events(grade, actor))
            for actor in ("assistant", "user")
        }
    violations = tuple(sorted(k for k, v in grade.invariants.items() if not v))
    new = tuple(k for k in violations if ref.invariants.get(k, True))
    outcome = {
        (True, True): "preserved",
        (True, False): "regression",
        (False, True): "improvement",
        (False, False): "persistent_failure",
    }
    return Comparison(
        case=case.id,
        reference=ref.passed,
        candidate=grade.passed,
        outcome=outcome[ref.passed, grade.passed],
        violations=violations,
        new_violations=new,
        behavior=behavior,
        missing=tuple(sorted(missing)),
        error=error or ("incomplete_evidence" if missing else None),
    )


def test(
    suite: Suite,
    agent: Callable,
    *,
    revision: str,
    root: Path = Path(".driftguard"),
    record_dir: Path | None = None,
    trace_key: bytes | None = None,
    private_content: bool = False,
    expected_digest: str | None = None,
) -> Report:
    """Compare each case against a verified snapshot without publishing changes."""
    _check(agent, revision)
    digest, snapshot, key = Store(root, suite.id).read()
    if expected_digest is not None and digest != expected_digest:
        raise ValueError("Unexpected baseline digest.")
    manifest = _manifest(suite, key)
    if snapshot.grades.keys() != manifest["fingerprints"].keys() or any(
        getattr(snapshot, k) != v for k, v in manifest.items()
    ):
        raise ValueError(
            "Incompatible suite, evaluator, cases or evidence requirements."
        )
    rows = tuple(
        _compare(
            suite,
            c,
            snapshot.grades[c.id],
            *record_case(
                _grade,
                suite,
                c,
                agent,
                key,
                directory=record_dir,
                revision=revision,
                source="test",
                private_root=Path(root) / "private-traces" if private_content else None,
                trace_key=trace_key,
            ),
        )
        for c in suite.cases
    )
    code = 3 if any(r.error for r in rows) else int(any(r.regression for r in rows))
    return Report(
        suite=suite.id,
        baseline_digest=digest,
        reference_revision=snapshot.revision,
        candidate_revision=revision,
        cases=rows,
        exit_code=code,
    )


test.__test__ = False
