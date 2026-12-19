"""No external service is required. All wire responses are synthetic."""

import json
import os
import socket
import subprocess
from types import SimpleNamespace

import pytest

from driftguard_evals import product_cli, telemetry
from driftguard_evals.cli import main
from driftguard_evals.environments.payments import PaymentEnvironment
from driftguard_evals.runtime.model import ScriptedModel
from driftguard_evals.runtime.ollama import OllamaModel
from driftguard_evals.telemetry import ENDPOINT, export_trace
from driftguard_evals.tracing.portable import Coverage, Event, Trace, write_trace

SECRET = "PRIVATE_CANARY"
KEY = "b" * 64


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    for key in os.environ.copy():
        if key.upper().startswith(("OTEL_", "OPENINFERENCE_")) or key.lower() in {
            "http_proxy",
            "https_proxy",
            "all_proxy",
        }:
            monkeypatch.delenv(key)


@pytest.fixture
def optional():
    pytest.importorskip("openinference.semconv.trace")
    pytest.importorskip("opentelemetry.sdk.trace")
    from driftguard_evals import _projection

    return _projection


def trace(n, passed):
    return Trace(
        suite=SECRET,
        case=SECRET,
        agent_revision=SECRET,
        evaluator_revision=SECRET,
        source="test" if not passed else "baseline",
        task="a" * 64,
        key_id=KEY,
        coverage=Coverage(tools="observed"),
        events=[Event(seq=i + 1, kind="operation", name="cart.add") for i in range(n)],
        termination="returned",
        passed=passed,
        invariants={SECRET: passed},
    )


@pytest.fixture
def pair(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    write_trace(trace(2, True), a)
    write_trace(trace(1, False), b)
    (tmp_path / "comparison.key").write_text(SECRET)
    (tmp_path / "private.json").write_text(SECRET)
    return a, b


def forbidden(*args, **kwargs):
    pytest.fail("unexpected external activity")


@pytest.fixture
def isolated_projection(monkeypatch):
    for obj, name in [
        (product_cli, "_load"),
        (ScriptedModel, "complete"),
        (OllamaModel, "complete"),
        (PaymentEnvironment, "execute"),
        (socket, "socket"),
        (socket, "getaddrinfo"),
        (subprocess, "Popen"),
        (telemetry, "HTTPConnection"),
    ]:
        monkeypatch.setattr(obj, name, forbidden)


def test_preview(optional, pair, isolated_projection, capsys):
    a, b = pair
    r = export_trace(b, compare_to=a)
    assert (
        r["delivery"] == "preview" and r["gate_exit_code"] == 1 and r["exit_code"] == 0
    )
    assert [len(s["events"]) for s in r["spans"]] == [2, 1, 0]
    assert main(["export", str(b), "--compare-to", str(a), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == r


def test_roots_and_links(optional):
    from opentelemetry import trace as ot

    parent = ot.NonRecordingSpan(ot.SpanContext(123, 456, False))
    with ot.use_span(parent):
        spans, _ = optional.project(trace(1, False), trace(2, True))
    assert len({s.context.trace_id for s in spans}) == 3
    assert all(
        s.parent is None
        and s.start_time <= s.end_time
        and s.attributes["driftguard.time_basis"] == "projection"
        for s in spans
    )
    assert [s.attributes["openinference.span.kind"] for s in spans] == [
        "CHAIN",
        "CHAIN",
        "EVALUATOR",
    ]
    assert [l.context for l in spans[2].links] == [s.context for s in spans[:2]]
    assert all(
        dict(s.resource.attributes) == {"service.name": "driftguard-evals"}
        for s in spans
    )
    assert spans[-1].attributes["driftguard.comparison.regression"]
    assert spans[1].attributes["driftguard.violations"] == 1
    assert spans[0].attributes["driftguard.coverage.model"] == "unavailable"


def test_channels(optional):
    def rich(members):
        events = [
            Event(seq=1, kind="model_response", token=KEY),
            Event(seq=2, kind="memory", members=members),
            Event(seq=3, kind="request", call_id=KEY, name=SECRET, token=KEY),
            Event(seq=4, kind="rejected", call_id=KEY),
            Event(seq=5, kind="request", actor="user", call_id=KEY, name=SECRET),
            Event(seq=6, kind="request", call_id="d" * 64, name=SECRET),
            Event(seq=7, kind="dispatch", call_id="d" * 64),
            Event(seq=8, kind="error", call_id="d" * 64, token=KEY),
        ]
        return trace(0, True).model_copy(
            update={
                "events": tuple(events),
                "coverage": Coverage(
                    tools="observed", model="observed", memory="observed"
                ),
                "source": "internal_v1",
            }
        )

    spans, _ = optional.project(rich([KEY, "f" * 64]), rich(["f" * 64, KEY]))
    attrs = spans[0].attributes
    assert attrs["driftguard.unresolved"] == 1 and attrs["driftguard.dispatches"] == 1
    assert spans[0].events[2].attributes["driftguard.resolution"] == "rejected"
    assert spans[0].events[4].attributes["driftguard.resolution"] == "unresolved"
    assert spans[0].events[5].attributes["driftguard.resolution"] == "error"
    assert spans[-1].attributes["driftguard.comparison.memory_order_changed"]
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans

    wire = encode_spans(spans).SerializeToString()
    for token in (
        SECRET,
        KEY,
        "token_count",
        "usage.input_tokens",
        "llm.model_name",
        "exception.message",
    ):
        assert token.encode() not in wire


def test_caps(optional):
    spans, _ = optional.project(trace(150, True), None)
    assert (
        len(spans[0].events) == 96 and spans[0].attributes["driftguard.omitted"] == 54
    )
    assert len(spans[0].attributes) <= 24 and all(
        len(e.attributes) <= 8 for e in spans[0].events
    )


def test_unknown_keys(optional, pair, tmp_path):
    a, _ = pair
    c = tmp_path / "c.json"
    write_trace(trace(1, False).model_copy(update={"key_id": "c" * 64}), c)
    result = export_trace(c, compare_to=a)
    assert result["exit_code"] == 3
    attrs = result["spans"][-1]["attributes"]
    assert not attrs["driftguard.comparison.comparable_keys"]
    assert "driftguard.comparison.regression" not in attrs


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:4318/v1/traces",
        "http://localhost:4318/v1/traces",
        "http://user@127.0.0.1:4318/v1/traces",
        "http://192.0.2.1:4318/v1/traces",
        ENDPOINT + "?foo",
        ENDPOINT + "#",
        ENDPOINT + "\n",
        "",
    ],
)
def test_no_external_endpoint(endpoint, pair, monkeypatch):
    monkeypatch.setattr(telemetry, "HTTPConnection", forbidden)
    assert export_trace(pair[0], endpoint=endpoint)["exit_code"] == 2


@pytest.mark.parametrize(
    "key",
    [
        "http_proxy",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "OTEL_EXPORTER_OTLP_HEADERS",
        "OTEL_RESOURCE_ATTRIBUTES",
        "OTEL_PYTHON_CONTEXT",
    ],
)
def test_ambient(key, pair, monkeypatch):
    monkeypatch.setattr(telemetry, "HTTPConnection", forbidden)
    monkeypatch.setenv(key, SECRET)
    receipt = export_trace(pair[0], endpoint=ENDPOINT)
    assert receipt["exit_code"] == 2 and SECRET not in str(receipt)


def test_bad_artifact(pair):
    pair[1].write_bytes(b"{}")
    assert export_trace(pair[1])["exit_code"] == 2


@pytest.mark.parametrize(
    "status,expected",
    [
        (200, "accepted"),
        (302, "rejected"),
        (503, "rejected"),
        ("timeout", "failed"),
        ("empty", "accepted"),
        ("warning", "accepted_with_warning"),
        ("partial", "partial"),
        ("malformed", "failed"),
        ("truncated", "invalid_response"),
    ],
)
def test_wire(optional, pair, isolated_projection, monkeypatch, status, expected):
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
        ExportTraceServiceRequest,
        ExportTraceServiceResponse,
    )

    a, b = pair
    before = [p.read_bytes() for p in pair]
    sent = []

    class Local:
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == 4318 and timeout == 3

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/traces"
            assert headers == {"Content-Type": "application/x-protobuf"}
            sent.append(body)

        def getresponse(self):
            if status == "timeout":
                raise TimeoutError(SECRET)
            r = ExportTraceServiceResponse()
            if status == "empty":
                r.partial_success.SetInParent()
            if status == "warning":
                r.partial_success.error_message = SECRET
            if status == "partial":
                r.partial_success.rejected_spans = 1
                r.partial_success.error_message = SECRET
            return SimpleNamespace(
                status=status if isinstance(status, int) else 200,
                getheader=lambda name, *_: (
                    "application/x-protobuf"
                    if name == "Content-Type"
                    else ("10" if status == "truncated" else None)
                ),
                read=lambda n: (
                    b"\xff" if status == "malformed" else r.SerializeToString()
                ),
            )

        def close(self):
            pass

    monkeypatch.setattr(telemetry, "HTTPConnection", Local)
    receipt = export_trace(b, compare_to=a, endpoint=ENDPOINT)
    assert receipt["exit_code"] == (0 if status in (200, "empty", "warning") else 3)
    assert receipt["delivery"] == expected and receipt["gate_exit_code"] == 1
    assert not receipt["persistence_confirmed"]
    assert (
        len(sent) == 1 and SECRET not in str(receipt) and SECRET.encode() not in sent[0]
    )
    spans = (
        ExportTraceServiceRequest.FromString(sent[0])
        .resource_spans[0]
        .scope_spans[0]
        .spans
    )
    assert len(spans) == 3 and len(spans[2].links) == 2
    assert [l.span_id for l in spans[2].links] == [s.span_id for s in spans[:2]]
    assert [len(s.events) for s in spans] == [2, 1, 0]
    assert before == [p.read_bytes() for p in pair]


def test_missing_required(optional, tmp_path):
    p = tmp_path / "required.json"
    write_trace(
        trace(0, True).model_copy(update={"required_invariants": ("missing",)}), p
    )
    assert export_trace(p)["exit_code"] == 3


def test_no_sdk_installed(pair, monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "driftguard_evals._projection", None)
    r = export_trace(pair[0])
    assert r["exit_code"] == 2 and "[telemetry]" in r["message"]


def test_operational_failure(optional, tmp_path):
    p = tmp_path / "broken.json"
    write_trace(
        trace(1, False).model_copy(
            update={
                "termination": "agent_failure",
                "passed": None,
                "incomplete": ("agent_failure",),
            }
        ),
        p,
    )
    r = export_trace(p)
    assert (
        r["exit_code"] == 3
        and r["spans"][0]["attributes"]["driftguard.operational_failure"]
    )
