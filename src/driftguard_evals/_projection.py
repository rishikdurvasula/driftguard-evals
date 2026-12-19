"""Optional OpenInference profile for projecting recorded evidence into local spans."""

from openinference.semconv.trace import OpenInferenceSpanKindValues, SpanAttributes
from opentelemetry.context import Context
from opentelemetry.metrics import NoOpMeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanLimits, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import Link

from driftguard_evals.tracing.inspection import diff_traces, resolve_calls
from driftguard_evals.tracing.portable import Trace

EVENT_LIMIT = 96
PROFILE = SpanAttributes.OPENINFERENCE_SPAN_KIND
PREFIX = "driftguard."
TERMINATIONS = {
    "completed",
    "returned",
    "turn_limit",
    "tool_call_limit",
    "tool_execution_error",
    "model_request_error",
    "model_connection_error",
    "invalid_model_response",
    "agent_failure",
    "evaluator_failure",
    "invalid_verdict",
}


def _project(span, trace: Trace, role: str):
    groups = resolve_calls(trace.events)
    refs = {}
    for index, group in enumerate(groups, 1):
        if group["status"] != "ambiguous":
            req = trace.events[group["requests"][0] - 1]
            refs[req.actor, req.call_id] = (index, group["status"])
    attributes = {
        "role": role,
        "source": trace.source,
        "recorded": True,
        "schema_version": trace.schema_version,
        "evaluation.outcome": "unscored"
        if trace.passed is None
        else "pass"
        if trace.passed
        else "fail",
        "invariants": len(trace.invariants),
        "violations": sum(not v for v in trace.invariants.values()),
        "termination": trace.termination
        if trace.termination in TERMINATIONS
        else "other",
        "incomplete": bool(
            trace.incomplete
            or set(trace.required_invariants) - trace.invariants.keys()
            or (
                trace.require_operations
                and (
                    trace.coverage.tools != "observed"
                    or any(g["status"] in ("unresolved", "ambiguous") for g in groups)
                )
            )
        ),
        "operational_failure": trace.termination not in ("completed", "returned"),
        "events": len(trace.events),
        "omitted": max(0, len(trace.events) - EVENT_LIMIT),
        "ambiguous": sum(g["status"] == "ambiguous" for g in groups),
        "unresolved": sum(g["status"] == "unresolved" for g in groups),
        "dispatches": sum(e.kind == "dispatch" for e in trace.events),
    }
    attributes.update(
        {"coverage." + k: v for k, v in trace.coverage.model_dump().items()}
    )
    span.set_attributes({PREFIX + k: v for k, v in attributes.items()})
    for e in trace.events[:EVENT_LIMIT]:
        fields = {"seq": e.seq, "actor": e.actor, "kind": e.kind}
        if e.name == "cart.add" and e.channel == "tools":
            fields["operation"] = "cart.add"
        if e.members is not None:
            fields["members"] = len(e.members)
        if e.changed is not None:
            fields["state_changed"] = e.changed
        if (e.actor, e.call_id) in refs and e.channel == "tools":
            fields["request"], fields["resolution"] = refs[e.actor, e.call_id]
        span.add_event(
            "driftguard.observation", {PREFIX + k: v for k, v in fields.items()}
        )


def _root(tracer, name, kind, links=()):
    return tracer.start_as_current_span(
        name,
        context=Context(),
        links=links,
        attributes={PROFILE: kind.value, "driftguard.time_basis": "projection"},
        record_exception=False,
        set_status_on_exception=False,
    )


def project(candidate: Trace, reference: Trace | None):
    """Time actual projection work. Generate independent roots even in an active span."""
    provider = TracerProvider(
        resource=Resource({"service.name": "driftguard-evals"}),
        sampler=ALWAYS_ON,
        shutdown_on_exit=False,
        meter_provider=NoOpMeterProvider(),
        span_limits=SpanLimits(
            max_attributes=24,
            max_events=EVENT_LIMIT,
            max_links=2,
            max_event_attributes=8,
            max_link_attributes=2,
            max_attribute_length=128,
        ),
    )
    memory = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    try:
        tracer = provider.get_tracer("driftguard_evals.projection", "1")
        links = []
        for role, t in (
            ("reference", reference),
            ("candidate" if reference else "single", candidate),
        ):
            if t is None:
                continue
            with _root(
                tracer, "driftguard.project", OpenInferenceSpanKindValues.CHAIN
            ) as span:
                _project(span, t, role)
                links.append(Link(span.get_span_context(), {"driftguard.role": role}))
        comparison = None
        if reference is not None:
            with _root(
                tracer,
                "driftguard.compare",
                OpenInferenceSpanKindValues.EVALUATOR,
                links,
            ) as span:
                comparison = diff_traces(reference, candidate)
                attrs = {
                    "comparable_keys": comparison["comparable_keys"],
                    "gate": comparison["exit_code"],
                    "incomplete": bool(comparison["incomplete"]),
                    "operational_failure": bool(comparison["operational_failures"]),
                    "ambiguous": any(
                        op["ambiguous_alignment"]
                        for op in comparison["operations"].values()
                    ),
                }
                if comparison["comparable_keys"]:
                    if comparison["regression"] or comparison["exit_code"] != 3:
                        attrs["regression"] = comparison["regression"]
                    for field in (
                        "memory_order",
                        "memory_membership_or_count",
                        "state",
                        "model",
                        "operational",
                    ):
                        if field in comparison["changes"]:
                            attrs[field + "_changed"] = True
                for side, value in (comparison["first_difference"] or {}).items():
                    if value is not None:
                        attrs["first." + side] = value
                span.set_attributes(
                    {"driftguard.comparison." + k: v for k, v in attrs.items()}
                )
        if not provider.force_flush(timeout_millis=1000):
            raise RuntimeError("Incomplete local flush")
        spans = memory.get_finished_spans()
        if len(spans) != (3 if reference else 1) or any(
            s.dropped_attributes or s.dropped_events or s.dropped_links for s in spans
        ):
            raise RuntimeError("Incomplete span capture")
        return spans, comparison
    finally:
        provider.shutdown()
