"""Case-local, passive observation for callable agents and historical projections."""

import hmac
import re
from contextvars import ContextVar
from pathlib import Path

from driftguard_evals.references import encode, fingerprint
from driftguard_evals.runtime.agent import ExecutionTrace
from driftguard_evals.runtime.model import AssistantMessage, ToolMessage
from driftguard_evals.tracing.inspection import resolve_calls
from driftguard_evals.tracing.portable import (
    END,
    MAX_BYTES,
    MAX_EVENTS,
    MAX_FIELD,
    Coverage,
    Event,
    Kind,
    Trace,
    _publish,
    write_trace,
)

_active = ContextVar("portable_trace", default=None)


def observe(
    kind: Kind,
    *,
    name=None,
    actor="assistant",
    call_id=None,
    value=None,
    changed=None,
    private=False,
):
    """Record a public label and digest. Only explicitly marked, sanitized text may be retained."""
    recorder = _active.get()
    if recorder is not None:
        recorder.add(
            kind,
            name=name,
            actor=actor,
            call_id=call_id,
            value=value,
            changed=changed,
            private=private,
        )


def capture_operations(operations):
    recorder = _active.get()
    if recorder is not None:
        try:
            recorder.operations(operations)
        except Exception:  # noqa: BLE001 - keep observation errors outside agent execution
            recorder.issues.add("invalid_observation")


class Capture:
    def __init__(self, key, private=False):
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError("A 32-byte comparison key is required.")
        self.private_size = 0
        self.key = hmac.digest(key, b"driftguard/portable/v1", "sha256")
        self.events = []
        self.coverage = {}
        self.issues = set()
        self.size = 0
        self.private = {} if private else None

    def token(self, domain, value):
        return fingerprint(self.key, [domain, value])

    def add(
        self,
        kind,
        *,
        name=None,
        actor="assistant",
        call_id=None,
        value=None,
        changed=None,
        private=False,
    ):
        if "limit" in self.issues:
            return
        try:
            if len(self.events) >= MAX_EVENTS or len(encode(value)) > MAX_FIELD:
                self.issues.add("limit")
                return
            seq = len(self.events) + 1
            members = None
            if kind == "memory":
                if not isinstance(value, (list, tuple)):
                    raise ValueError
                if len(value) > MAX_EVENTS:
                    self.issues.add("limit")
                    return
                members = tuple(self.token("member", v) for v in value)
            event = Event(
                seq=seq,
                kind=kind,
                name=name,
                actor=actor,
                changed=changed,
                call_id=self.token("call", call_id) if call_id is not None else None,
                token=self.token(kind, value)
                if value is not None and members is None
                else None,
                members=members,
            )
            self.size += len(event.model_dump_json()) + 1
            if self.size > MAX_BYTES - 16384:
                self.issues.add("limit")
                return
            self.events.append(event)
            self.coverage[event.channel] = "observed"
            if private and self.private is not None and isinstance(value, str):
                if re.search(
                    r"(?i)bearer\s|password|api[_-]?key|secret|credential|authorization|private key|sk-|token[=:]",
                    value,
                ):
                    value = "[redacted]"
                self.private_size += len(encode(value)) + 16
                if self.private_size > MAX_BYTES:
                    self.issues.add("limit")
                    return
                self.private[str(seq)] = value
        except Exception:  # noqa: BLE001 - recording must not interrupt the agent
            self.issues.add("invalid_observation")

    def operations(self, operations):
        if operations is None:
            return
        self.coverage["tools"] = "observed"
        explicit = {(e.actor, e.call_id): e for e in self.events if e.kind == "request"}
        ends = {(e.actor, e.call_id): e for e in self.events if e.kind in END}
        sent = {(e.actor, e.call_id) for e in self.events if e.kind == "dispatch"}
        for i, op in enumerate(operations):
            if "limit" in self.issues:
                break
            if isinstance(op, str):
                if explicit:
                    self.issues.add("overlapping_sources")
                else:
                    self.add("operation", name=op)
                continue
            ident = op.call_id or ["missing", i]
            ref = (op.participant, self.token("call", ident))
            fields = {"actor": op.participant, "call_id": ident}
            status = "success" if op.status == "executed" else op.status
            if ref in explicit:
                request = explicit[ref]
                if request.name != op.name or request.token != self.token(
                    "request", op.arguments
                ):
                    self.issues.add("conflicting_request")
                if ref in ends:
                    end = ends[ref]
                    if (
                        end.kind != status
                        or (
                            op.response is not None
                            and end.token != self.token(status, op.response)
                        )
                        or (
                            op.state_changed is not None
                            and end.changed != op.state_changed
                        )
                    ):
                        self.issues.add("conflicting_response")
                    continue
            else:
                self.add("request", name=op.name, value=op.arguments, **fields)
            if op.status == "executed" and ref not in sent:
                self.add("dispatch", **fields)
            self.add(
                status if op.call_id else "ambiguous",
                value=op.response,
                changed=op.state_changed,
                **fields,
            )

    def finish(self, **fields):
        if any(
            r["status"] in ("ambiguous", "unresolved")
            for r in resolve_calls(self.events)
        ):
            self.coverage["tools"] = "partial"
            if fields.get("require_operations"):
                self.issues.add("operation_association")
        if self.issues:
            self.coverage = {k: "partial" for k in self.coverage}
        return Trace(
            coverage=Coverage(**self.coverage),
            events=self.events,
            incomplete=sorted(self.issues),
            key_id=self.token("id", 1),
            **fields,
        )


def record_case(
    grade_fn,
    suite,
    case,
    agent,
    key,
    *,
    directory,
    revision,
    source,
    private_root,
    trace_key,
):
    if trace_key is not None and (
        not isinstance(trace_key, bytes) or len(trace_key) != 32
    ):
        raise ValueError("Use a 32-byte trace key.")
    if directory is None:
        if private_root is not None:
            raise ValueError("Private content requires --record-dir.")
        return grade_fn(suite, case, agent, key)
    capture = Capture(
        trace_key if trace_key is not None else key, private_root is not None
    )
    token = _active.set(capture)
    try:
        grade, error = grade_fn(suite, case, agent, key)
    finally:
        _active.reset(token)
    try:
        if error:
            capture.issues.add(error)
        if grade is not None:
            if suite.require_operations and (
                grade.events is None or any(e.incomplete for e in grade.events)
            ):
                capture.issues.add("operations")
            capture.issues.update(
                set(suite.required_invariants) - grade.invariants.keys()
            )
        trace = capture.finish(
            suite=suite.id,
            case=case.id,
            source=source,
            agent_revision=revision,
            evaluator_revision=suite.evaluator_revision,
            task=capture.token("task", case.model_dump(mode="json")),
            termination=error or "returned",
            passed=grade.passed if grade else None,
            invariants=grade.invariants if grade else {},
            required_invariants=suite.required_invariants,
            require_operations=suite.require_operations,
        )
        path = Path(directory) / suite.id / case.id / "0.json"
        write_trace(trace, path)
        if capture.private:
            _publish(
                Path(private_root) / (str(trace.trace_id) + ".json"),
                encode(capture.private),
            )
        if trace.incomplete and not error:
            return grade, "incomplete_recording"
    except (ValueError, OSError, TypeError):
        return grade, error or "recording_failed"
    return grade, error


def project_trace(
    trace: ExecutionTrace,
    *,
    key: bytes,
    suite: str,
    case: str,
    agent_revision: str,
    evaluator_revision: str,
) -> Trace:
    """Project internal v1 in memory. Never restore or invoke the archived environment."""
    c = Capture(key)
    c.coverage["tools"] = "observed"
    c.add("state", name="initial", value=trace.initial_snapshot.fingerprint)
    if trace.memory_context is not None:
        c.add(
            "memory", value=[str(ep.memory_id) for ep in trace.memory_context.episodes]
        )
    pending = []
    for index, msg in enumerate(trace.messages):
        if isinstance(msg, AssistantMessage):
            if pending:
                c.issues.add("unmatched_batch")
            c.add("model_response", value=msg.content)
            pending = [(f"{index}.{i}", op) for i, op in enumerate(msg.tool_calls)]
            for cid, op in pending:
                c.add("request", name=op.name, call_id=cid, value=op.arguments)
        elif isinstance(msg, ToolMessage):
            if not pending or pending[0][1].name != msg.tool_name:
                c.issues.add("unmatched_response")
                continue
            cid, _ = pending.pop(0)
            c.add("dispatch", call_id=cid)
            c.add(
                "success" if msg.result.success else "error",
                call_id=cid,
                value=msg.result.model_dump(mode="json"),
            )
    reason = trace.termination_reason
    for cid, _ in pending:
        kind = {"tool_call_limit": "rejected", "tool_execution_error": "skipped"}.get(
            reason, "unresolved"
        )
        c.add(kind, call_id=cid)
    if trace.model_calls is not None:
        c.add("operational", name="model_calls", value=trace.model_calls)
    c.add("state", name="final", value=trace.final_snapshot.fingerprint)
    provider = trace.model_settings.get("provider")
    return c.finish(
        suite=suite,
        case=case,
        source="internal_v1",
        agent_revision=agent_revision,
        evaluator_revision=evaluator_revision,
        task=c.token("task", trace.task.model_dump(mode="json")),
        provider=provider if provider in ("ollama", "scripted") else None,
        model_config_digest=c.token("config", trace.model_settings),
        termination=reason,
        passed=trace.outcome.success,
        invariants={},
    )
