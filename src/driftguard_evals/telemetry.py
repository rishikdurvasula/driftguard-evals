"""Explicit local export. Optional dependencies are loaded only on request."""

import os
from http.client import HTTPConnection
from pathlib import Path

from driftguard_evals.tracing.portable import load_trace

ENDPOINT = "http://127.0.0.1:4318/v1/traces"


def _submit(spans):
    # Use the official OTLP encoder with a direct, single-attempt HTTP transport.
    # No environment configuration, implicit headers, redirects or proxy discovery.
    from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
        ExportTraceServiceResponse,
    )

    body = encode_spans(spans).SerializeToString()
    connection = HTTPConnection("127.0.0.1", 4318, timeout=3)
    try:
        connection.request(
            "POST", "/v1/traces", body, {"Content-Type": "application/x-protobuf"}
        )
        response = connection.getresponse()
        if (
            response.status != 200
            or response.getheader("Content-Type", "").split(";")[0].strip()
            != "application/x-protobuf"
        ):
            return "rejected"
        payload = response.read(65537)
        # An empty protobuf is valid only when the response is complete.
        declared = response.getheader("Content-Length")
        if len(payload) > 65536 or (
            declared is not None and declared.strip() != str(len(payload))
        ):
            return "invalid_response"
        reply = ExportTraceServiceResponse.FromString(payload)
        if reply.partial_success.rejected_spans:
            return "partial"
        if reply.partial_success.error_message:
            return "accepted_with_warning"
        return "accepted"
    finally:
        connection.close()


def _preview(span):
    return {
        "name": span.name,
        "attributes": dict(span.attributes),
        "links": [link.attributes["driftguard.role"] for link in span.links],
        "events": [dict(event.attributes) for event in span.events],
    }


def export_trace(
    path: Path | str,
    *,
    compare_to: Path | str | None = None,
    endpoint: str | None = None,
) -> dict:
    """Preview portable observations or submit once to the literal local OTLP endpoint."""
    receipt = {"exit_code": 2, "delivery": "not_sent", "persistence_confirmed": False}
    if endpoint is not None and (type(endpoint) is not str or endpoint != ENDPOINT):
        return receipt | {"message": "Only " + ENDPOINT + " is allowed."}
    if any(k.upper().startswith(("OTEL_", "OPENINFERENCE_")) for k in os.environ):
        return receipt | {
            "message": "Use a clean environment without ambient telemetry settings."
        }
    if endpoint and any(
        k.lower() in {"http_proxy", "https_proxy", "all_proxy"} and v
        for k, v in os.environ.items()
    ):
        return receipt | {
            "message": "Unset proxy variables for explicit loopback export."
        }
    try:
        candidate = load_trace(path)
        reference = load_trace(compare_to) if compare_to is not None else None
    except (ValueError, OSError):
        return receipt | {
            "message": "Invalid trace. Check the path, schema and digest."
        }
    try:
        from driftguard_evals._projection import project
    except ImportError:
        return receipt | {
            "message": "Install driftguard-evals[telemetry] on Python 3.11 through 3.15."
        }
    try:
        spans, diff = project(candidate, reference)
        receipt["spans"] = [_preview(s) for s in spans]
    except ValueError:
        return receipt | {
            "message": "Incompatible traces. Check case and evaluator identities."
        }
    except Exception:  # noqa: BLE001 - suppress dependency exception content
        return receipt | {"exit_code": 3, "message": "Local projection failed."}
    if diff is not None:
        receipt["gate_exit_code"] = diff["exit_code"]
    incomplete = any(s.attributes.get("driftguard.incomplete") for s in spans) or bool(
        diff and diff["incomplete"]
    )
    receipt["exit_code"] = 3 if incomplete else 0
    if incomplete:
        receipt["message"] = (
            "Evidence incomplete. Review coverage and key compatibility."
        )
    if endpoint is None:
        return receipt | {"delivery": "preview"}
    try:
        delivery = _submit(spans)
    except Exception:  # noqa: BLE001 - collector errors may contain sensitive details
        delivery = "failed"
    receipt["delivery"] = delivery
    if delivery not in ("accepted", "accepted_with_warning"):
        receipt.update(
            exit_code=3, message="OTLP submission failed or was not fully accepted."
        )
    return receipt


def render_receipt(receipt):
    lines = [f"Export {receipt['delivery']} · persistence unconfirmed"]
    for span in receipt.get("spans", []):
        fields = span["attributes"]
        if span["name"] == "driftguard.project":
            lines.append(
                f"Recorded {fields['driftguard.role']} · {fields['driftguard.evaluation.outcome']} · {fields['driftguard.events']} events · {fields['driftguard.omitted']} omitted"
            )
            lines.extend(
                f"  {event['driftguard.seq']} {event['driftguard.kind']} {event.get('driftguard.operation', '')}"
                for event in span["events"]
            )
        else:
            lines.append(
                f"Comparison · regression {fields.get('driftguard.comparison.regression', 'unknown')} · gate {receipt['gate_exit_code']} · {len(span['links'])} links"
            )
    if "message" in receipt:
        lines.append(receipt["message"])
    return "\n".join(lines)
