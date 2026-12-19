"""Read pinned Sierra text results without executing benchmark or provider code."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from driftguard_evals.observations import Operation, Participant
from driftguard_evals.regression.evidence import Behavior, align_operations
from driftguard_evals.schemas import DriftGuardModel, NonEmptyStr, Payload
from driftguard_evals.tracing.snapshots import canonical_json, state_fingerprint

REVISION = "989d3285ae669e49503324bdb9981bf14fccedeb"
Key = tuple[str, int]


class Execution(DriftGuardModel):
    simulation_id: NonEmptyStr
    task_id: NonEmptyStr
    trial: int | None
    seed: int | None
    reward: float | None
    reward_info: Payload | None
    termination: str
    seconds: float
    operations: tuple[Operation, ...] | None
    orphan_responses: tuple[Payload, ...]
    language_context: Payload | None
    conditions: Payload


class Run(DriftGuardModel):
    benchmark: Literal["tau2-2.0.0"] = "tau2-2.0.0"
    commit: str
    revision: NonEmptyStr
    source: str
    sha256: str
    info: Payload
    task_hashes: dict[str, str]
    trials: int
    executions: tuple[Execution, ...]
    missing: tuple[Key, ...]


class Difference(DriftGuardModel):
    task_id: str
    trial: int | None
    outcome: Literal[
        "preserved",
        "new_failure",
        "recovered",
        "persistent_failure",
        "unscored",
        "infrastructure",
        "incompatible",
        "unmatched",
        "missing",
    ]
    reasons: tuple[str, ...] = ()
    rewards: tuple[float | None, float | None] | None = None
    reward_delta: float | None = None
    terminations: tuple[str, str] | None = None
    duration_delta: float | None = None
    behavior: dict[Participant, Behavior] | None = None
    incomplete_operations: bool = False


# Validate the consumed subset, leaving upstream metadata intact on the run.
class _Record(BaseModel):
    model_config = ConfigDict(
        strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


class _Check(_Record):
    participant: Participant
    call_id: NonEmptyStr
    before: NonEmptyStr
    after: NonEmptyStr


class _State(_Record):
    sha256: str
    simulation_id: str
    checks: list[_Check]


def _attach_state(run: Run, path: Path | str) -> Run:
    evidence = _State.model_validate(
        json.loads(Path(path).read_bytes(), object_pairs_hook=_unique)
    )
    if run.sha256 != evidence.sha256:
        raise ValueError("State evidence belongs to another artifact.")
    checks = {(c.participant, c.call_id): c for c in evidence.checks}
    if len(checks) != len(evidence.checks):
        raise ValueError("Duplicate state evidence.")
    executions = list(run.executions)
    for i, execution in enumerate(executions):
        if execution.simulation_id != evidence.simulation_id:
            continue
        operations = list(execution.operations or ())
        for j, op in enumerate(operations):
            check = checks.pop((op.participant, op.call_id), None)
            if check:
                if op.status in ("ambiguous", "unresolved", "rejected"):
                    raise ValueError("State evidence lacks a unique executed request.")
                operations[j] = op.model_copy(
                    update={"state_changed": check.before != check.after}
                )
        if not checks:
            if operations:
                executions[i] = execution.model_copy(
                    update={"operations": tuple(operations)}
                )
            return run.model_copy(update={"executions": tuple(executions)})
    raise ValueError("Unmatched state evidence.")


class _Call(_Record):
    id: str = ""
    name: NonEmptyStr
    arguments: Payload
    requestor: Participant | None = None


class _Message(_Record):
    role: Literal["assistant", "user", "system", "tool"]
    tool_calls: list[_Call] | None = None
    id: str | None = None
    requestor: Participant | None = None
    content: str | None = None
    error: bool | None = None
    execution_status: Literal["executed", "rejected"] | None = None


class _Reward(_Record):
    reward: float = Field(ge=0, le=1)
    reward_breakdown: dict[str, float] | None = None
    reward_basis: list[str] | None = None


class _Simulation(_Record):
    id: NonEmptyStr
    task_id: NonEmptyStr
    trial: int | None = Field(default=None, ge=0)
    seed: int | None = None
    mode: Literal["half_duplex"]
    duration: float = Field(ge=0)
    termination_reason: Literal[
        "user_stop",
        "agent_stop",
        "max_steps",
        "timeout",
        "too_many_errors",
        "agent_error",
        "user_error",
        "infrastructure_error",
        "context_window_exceeded",
        "unexpected_error",
    ]
    reward_info: _Reward | None = None
    messages: list[_Message] | None = None
    agent_voice: None = None
    speech_environment: None = None
    ticks: None = None
    language_context: Payload | None = None


class _Info(_Record):
    git_commit: Literal["989d3285ae669e49503324bdb9981bf14fccedeb"]
    language: Literal["en"]
    environment_info: Payload
    agent_info: Payload
    user_info: Payload
    max_steps: int = Field(gt=0)
    max_errors: int = Field(ge=0)
    num_trials: int = Field(gt=0)
    seed: int | None = None
    communicate_scoring: Payload | None = None


class _Results(_Record):
    info: _Info
    tasks: list[Payload] = Field(min_length=1)
    simulations: list[_Simulation]
    simulation_index: None = None


def _operations(messages):
    if messages is None:
        return None, ()
    requests = []
    replies = defaultdict(list)
    for index, msg in enumerate(messages):
        if msg.role == "tool":
            if msg.tool_calls:
                raise ValueError("A tool response cannot request tools.")
            replies[(msg.requestor, msg.id)].append((index, msg))
        for call in msg.tool_calls or ():
            if msg.role == "system" or call.requestor not in (None, msg.role):
                raise ValueError("Tool request conflicts with participant role.")
            requests.append(((msg.role, call.id), index, call))
    counts = Counter(key for key, _, _ in requests)
    operations = []
    used = set()
    for key, index, call in requests:
        matches = replies.get(key, [])
        response = None
        if (
            not call.id
            or counts[key] > 1
            or len(matches) > 1
            or (matches and matches[0][0] <= index)
        ):
            status = "ambiguous"
        elif not matches:
            status = "unresolved"
        else:
            pos, response = matches[0]
            used.add(pos)
            if response.execution_status == "rejected":
                status = "rejected"
            elif response.error:
                status = "error"
            elif response.execution_status == "executed" and response.error is False:
                status = "executed"
            else:
                status = "returned"
        operations.append(
            Operation(
                participant=key[0],
                call_id=call.id,
                name=call.name,
                arguments=call.arguments,
                status=status,
                response=response.content if response else None,
                error=response.error if response else None,
                state_changed=False if status == "rejected" else None,
            )
        )
    return tuple(operations), tuple(
        m.model_dump(mode="json")
        for group in replies.values()
        for pos, m in group
        if pos not in used
    )


def _unique(items):
    result = {}
    for k, v in items:
        if k in result:
            raise ValueError("Duplicate JSON field in results.")
        result[k] = v
    return result


def read_tau_results(
    path: Path | str, *, revision: str, state: Path | str | None = None
) -> Run:
    """Read one monolithic English retail text file. Trial indices start at zero."""
    file = Path(path)
    data = file.read_bytes()
    try:
        raw = json.loads(
            data, object_pairs_hook=_unique, parse_constant=_invalid_constant
        )
        result = _Results.model_validate(raw)
    except ValidationError as error:
        raise ValueError(
            f"Expected tau2 v2.0.0 English retail half_duplex results at {REVISION}: {error}"
        ) from error
    info = result.info
    if info.environment_info.get("domain_name") != "retail" or not isinstance(
        info.environment_info.get("policy"), str
    ):
        raise ValueError("Expected retail environment_info with policy.")
    for actor in (info.agent_info, info.user_info):
        if (
            not isinstance(actor.get("implementation"), str)
            or not actor["implementation"].strip()
            or actor.get("voice_settings") is not None
        ):
            raise ValueError("Expected a text participant with an implementation.")
    hashes = {}
    for task in result.tasks:
        key = task.get("id")
        if (
            not isinstance(key, str)
            or not key.strip()
            or key in hashes
            or not isinstance(task.get("evaluation_criteria"), dict)
        ):
            raise ValueError("Expected unique task IDs and evaluation criteria.")
        hashes[key] = state_fingerprint(task)
    seen = set()
    ids = set()
    executions = []
    for sim, source in zip(result.simulations, raw["simulations"], strict=True):
        key = (sim.task_id, sim.trial)
        if sim.task_id not in hashes or (
            sim.trial is not None and sim.trial >= info.num_trials
        ):
            raise ValueError(f"Unknown task or out-of-range trial {key}.")
        if (sim.trial is not None and key in seen) or sim.id in ids:
            raise ValueError(f"Duplicate simulation or trial {key}.")
        seen.add(key)
        ids.add(sim.id)
        operations, orphans = _operations(sim.messages)
        executions.append(
            Execution(
                simulation_id=sim.id,
                task_id=sim.task_id,
                trial=sim.trial,
                seed=sim.seed,
                reward=sim.reward_info.reward if sim.reward_info else None,
                reward_info=source.get("reward_info"),
                termination=sim.termination_reason,
                seconds=sim.duration,
                operations=operations,
                orphan_responses=orphans,
                language_context=sim.language_context,
                conditions={
                    k: source.get(k)
                    for k in ("policy", "complication", "evaluation_type")
                },
            )
        )
    missing = tuple(
        (task, t)
        for task in hashes
        for t in range(info.num_trials)
        if (task, t) not in seen
    )
    run = Run(
        commit=info.git_commit,
        revision=revision,
        source=str(file),
        sha256=sha256(data).hexdigest(),
        info=raw["info"],
        task_hashes=hashes,
        trials=info.num_trials,
        executions=tuple(executions),
        missing=missing,
    )

    return _attach_state(run, state) if state is not None else run


def _invalid_constant(value):
    raise ValueError(f"Nonfinite number: {value}")


def _events(execution, role):
    return [
        (
            (op.name, canonical_json(op.arguments)),
            canonical_json(
                {"status": op.status, "error": op.error, "content": op.response}
            ),
        )
        for op in execution.operations
        if op.participant == role
    ]


def compare_external_runs(baseline: Run, candidate: Run) -> tuple[Difference, ...]:
    """Compare only attested task/trial pairs. Trace differences are observational."""
    a, b = baseline, candidate
    ignore = {"agent_info", "num_trials", "language_tasks"}
    conditions = sorted(
        k
        for k in (a.info.keys() | b.info.keys()) - ignore
        if a.info.get(k) != b.info.get(k)
    )
    if a.commit != b.commit or a.benchmark != b.benchmark:
        conditions.append("benchmark")
    if a.revision == b.revision and a.info["agent_info"] != b.info["agent_info"]:
        conditions.append("undeclared agent change")
    left, right = (
        {(e.task_id, e.trial): e for e in run.executions if e.trial is not None}
        for run in (a, b)
    )
    rows = [
        Difference(
            task_id=e.task_id,
            trial=None,
            outcome="unmatched",
            reasons=(f"{side} missing trial index",),
        )
        for side, run in (("baseline", a), ("candidate", b))
        for e in run.executions
        if e.trial is None
    ]
    for key in sorted(set(left) | set(right) | set(a.missing) | set(b.missing)):
        task, trial = key
        x, y = left.get(key), right.get(key)
        if not x or not y:
            rows.append(
                Difference(
                    task_id=task,
                    trial=trial,
                    outcome="unmatched" if x or y else "missing",
                    reasons=tuple(
                        name
                        for name, item in (("baseline", x), ("candidate", y))
                        if not item
                    ),
                )
            )
            continue
        reasons = conditions.copy()
        if a.task_hashes[task] != b.task_hashes[task]:
            reasons.append("task definition")
        if x.conditions != y.conditions:
            reasons.append("simulation configuration")
        if x.seed is None or x.seed != y.seed:
            reasons.append("missing or different simulation seed")
        if (
            x.language_context != y.language_context
            or any(
                not isinstance(r.info.get("language_tasks", {}), dict) for r in (a, b)
            )
            or a.info.get("language_tasks", {}).get(task)
            != b.info.get("language_tasks", {}).get(task)
        ):
            reasons.append("language context")
        if (
            "infrastructure_error" not in (x.termination, y.termination)
            and x.reward_info
            and y.reward_info
            and x.reward_info.get("reward_basis") != y.reward_info.get("reward_basis")
        ):
            reasons.append("reward basis")
        if reasons:
            rows.append(
                Difference(
                    task_id=task,
                    trial=trial,
                    outcome="incompatible",
                    reasons=tuple(reasons),
                )
            )
            continue
        scores = x.reward, y.reward
        if "infrastructure_error" in (x.termination, y.termination):
            outcome = "infrastructure"
        elif None in scores:
            outcome = "unscored"
        else:
            outcome = {
                (True, True): "preserved",
                (True, False): "new_failure",
                (False, True): "recovered",
                (False, False): "persistent_failure",
            }[x.reward == 1, y.reward == 1]
        available = x.operations is not None and y.operations is not None
        diff = (
            {
                role: align_operations(_events(x, role), _events(y, role))
                for role in ("assistant", "user")
            }
            if available
            else None
        )
        incomplete = not available or any(
            r.orphan_responses
            or any(op.status in ("unresolved", "ambiguous") for op in r.operations)
            for r in (x, y)
        )
        rows.append(
            Difference(
                task_id=task,
                trial=trial,
                outcome=outcome,
                rewards=scores,
                reward_delta=None
                if outcome in ("unscored", "infrastructure")
                else y.reward - x.reward,
                terminations=(x.termination, y.termination),
                duration_delta=y.seconds - x.seconds,
                behavior=diff,
                incomplete_operations=incomplete,
            )
        )
    return tuple(rows)
