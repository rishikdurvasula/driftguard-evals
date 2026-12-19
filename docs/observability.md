# Inspect recorded traces with OpenTelemetry

Install the optional extra in a clean virtual environment from a local build.
Python 3.11–3.15 is the intersection of package requirements. Verification used 3.11.1.

```sh
uv build
uv pip install "dist/driftguard_evals-0.1.0-py3-none-any.whl[telemetry]"
```

In the [recorded cart example](getting_started.md#record-compare-and-inspect), preview a single trace or compare two. No agent, model or service is needed.

```sh
driftguard export after/cart/two/0.json
driftguard export after/cart/two/0.json --compare-to before/cart/two/0.json --format json
```

```python
from driftguard_evals.telemetry import export_trace

receipt = export_trace("after/cart/two/0.json", compare_to="before/cart/two/0.json")
print(receipt["delivery"], receipt["exit_code"], receipt["gate_exit_code"])
# preview 0 1
```

For submission, first verify that you control the local receiver and its downstream configuration. A local process could forward data. The only supported endpoint is the literal URL below. The SDK accepts the same string as `endpoint=`.

```sh
driftguard export after/cart/two/0.json --compare-to before/cart/two/0.json --endpoint http://127.0.0.1:4318/v1/traces
```

## What the spans mean

Projection scope `driftguard_evals.projection` version 1 uses OpenTelemetry INTERNAL roots and OpenInference 0.1.48 `openinference.span.kind`. OTLP/HTTP protobuf carries these attributes.

| Span or event | Evidence |
|---|---|
| `driftguard.project` (CHAIN) | One independent root per artifact. Role, recorded source including replay provenance when present, schema, channel coverage, termination, operational failure, outcome and invariant counts. |
| `driftguard.observation` | Sequence, actor and recorded kind. Correlated tool requests use local ordinals and resolution, including rejection or unresolved calls. Dispatch and returned results require recorded evidence. Ambiguous groups remain unlinked. Memory counts and state change flags appear when known. |
| `driftguard.compare` (EVALUATOR) | Links identify both roots by role. Gate, comparability, incompleteness, regression when established, first difference and changes including memory membership or order come from the existing comparison. Different keys preclude protected comparisons. |

Times measure current projection and comparison work. Event timestamps mark insertion. Read sequence for historical order. Model coverage can be unavailable. Fingerprints never supply token counts or durations. The cart example records operation labels only, with no evidence of actual dispatch.

Only `service.name=driftguard-evals` is attached to the resource. The first 96 events are kept, with `driftguard.omitted` reporting overflow. Limits are 24 span attributes, eight per event and 128 characters per value. Only the fixed tool label `cart.add` passes through. Keys, fingerprints, private sidecars, inputs, outputs, model content, exception text and environment metadata are excluded. Counts and outcomes can still be sensitive.

## Delivery contract

The dedicated provider flushes locally. Ambient OTEL_ and OPENINFERENCE_ settings are rejected. Delivery rejects proxy settings, credentials, alternate endpoints and redirects. The official encoder feeds one direct HTTP request with a three-second socket timeout and a 64 KiB response limit. No automatic retry occurs.

- **0** means preview or accepted submission. A warning with zero rejections yields `accepted_with_warning`. Collector text stays private.
- **2** covers configuration, absent extra, invalid artifacts and incompatible identities.
- **3** covers missing required evidence or export failure including rejected spans. Incomplete evidence may still be submitted. Inspect `delivery` separately.

The comparison's `gate_exit_code` remains independent. Acceptance does not establish durable storage. `persistence_confirmed` is always false.

## Verification scope

The [design review](telemetry_plan.md) links the upstream versions. SDK and HTTP exporter 1.46.2 and OpenInference conventions 0.1.48 resolved without changes. All three are Apache-2.0. The 21 locked runtime dependencies reviewed through version-specific PyPI metadata had no listed active advisories or entirely yanked releases at review time. This snapshot cannot rule out undisclosed issues. Preserve applicable licenses and notices when redistributing, including MIT, BSD, PSF and Apache terms and MPL-2.0 covered source obligations for certifi.

Only [Collector Core 0.167.0 for Darwin arm64](https://github.com/open-telemetry/opentelemetry-collector-releases/releases/tag/v0.167.0) was tested. The 44,673,965-byte archive matched the release digest and published SHA-256 file, `ba39677e0979803ea29252961bc8ba502031aa84c9efa3b568eb8b62dffc0e40`. Signature verification was unavailable. The sole listener was OTLP HTTP on 127.0.0.1:4318. Internal metrics were disabled. The traces pipeline used a 256 MiB memory limiter and detailed local debug output only. No Phoenix, Jaeger, Grafana or persistent store was tested. See [measurements](progress.md#milestone-5--implementation-and-verification).
