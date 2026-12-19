# DriftGuard

DriftGuard tests Python agents against an approved reference and shows where their recorded behavior diverged. Run the checks locally without a model or API key.

A shopping agent can return successfully after adding one item when the customer ordered two. An independent evaluator checks the cart. Recorded operations help explain the failure even when the final answer sounds plausible.

## Install from a local build

The verified installation path uses a checkout, uv and Python 3.11 on a POSIX shell. Public PyPI installation is unverified. Initial dependency downloads may require internet access.

```sh
project="$PWD"
demo=$(mktemp -d)
export UV_CACHE_DIR="$demo/cache"
uv build --out-dir "$demo/dist"
cd "$demo"
uv venv --python 3.11 .venv
. .venv/bin/activate
uv pip install dist/*.whl
driftguard doctor
```

## Catch a missing operation

Run these commands in the new directory. The example needs no model or API key.

```sh
driftguard init
driftguard baseline --agent reference --revision v1 --approve --record-dir before
driftguard test --agent reference --revision v1
driftguard test --agent candidate --revision v2 --record-dir after
```

The reference passes. The candidate exits 1 intentionally. This is the captured report, with the run-specific baseline header omitted.

```text
two  PASS → FAIL  regression
  assistant first difference at operation 2
    removed cart.add
    Repeated operations make alignment ambiguous
Diagnosis unavailable (no replay state)
1 cases · 1 regressions · exit 1
```

The missing call is observable. Repeated calls make it ambiguous which instance disappeared. The report cannot establish the cause.

## Connect your agent

Open the generated `suite.py`. Replace its candidate function with a synchronous callable taking the case input and returning a JSON-compatible value or a `Result` with observed operations. Keep grading separate from the agent. You can run the same suite from Python.

```python
from driftguard_evals.sdk import test
from suite import candidate, suite

report = test(suite, candidate, revision="v2")
print(report.text())
raise SystemExit(report.exit_code)
```

Only load trusted Python suites locally. Keep the private `.driftguard/` store out of Git. See [integration and baseline approval](docs/getting_started.md).

## Inspect a recorded execution

```sh
driftguard diff before/cart/two/0.json after/cart/two/0.json
driftguard replay after/cart/two/0.json --mode playback
```

The diff returns 1. Playback returns 0 after displaying the failed recording without running the agent again. [Run the short terminal demo](docs/demonstration.md) or read the [trace contract](docs/portable_traces.md).

## CI and observability

The [consumer workflow](docs/consumer_ci.md) grades bounded public cart answers on separate jobs. Private GitHub Actions checks accepted the passing cart and rejected the regression. Fork safety and merge enforcement remain unverified. The optional [telemetry extra](docs/observability.md) projects recorded evidence into OpenTelemetry spans with OpenInference attributes. Preview stays local. Explicit loopback delivery was verified with Collector Core.

## Architecture

```mermaid
flowchart TD
  subgraph ordinary["External agent regression tests"]
    API["Callable SDK and CLI"] -->|runs| Agent["External agent or trusted answer adapter"]
    Agent --> Eval["Independent evaluator"]
    Eval -->|approved reference| Base["Immutable baseline snapshots"]
    Eval -->|candidate grade| Gate["Regression comparison"]
    Base --> Gate
    API -->|optional recording| Trace["Portable execution traces"]
    Trace --> Inspect["Diff and playback"]
    Trace --> Export["Optional OpenTelemetry export"]
    CI["Consumer CI grader"] --> API
    Gate --> Report["Report and exit code"]
  end
  subgraph research["Controlled research environments only"]
    State["Restorable state and frozen memory context"] --> Replay["Counterfactual diagnosis"]
    Replay --> Validate["Repair screening and holdout validation"]
    Validate -->|accepted| Journal["Reversible overlay and rollback"]
  end
```

The research runtime requires isolated tool effects and reproducible state. A portable recording alone cannot restore an arbitrary external service. See [architecture](docs/architecture.md).

## Research findings

In the [locked live evaluation](docs/research_report.md), task alerts caught 3 of 8 labeled positives with 3 correct alerts out of 3. All drifted comparators achieved 18/24 successes. There was no demonstrated recovery advantage. No repair passed validation. [Results by evidence source](docs/results.md) separates live findings from scripted engineering tests.

Rishik Durvasula directed development with AI assistance in implementation, testing and documentation.

[Documentation](docs/README.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [Apache 2.0](LICENSE) · [Notice](NOTICE)
