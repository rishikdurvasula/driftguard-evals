# Contributing to DriftGuard

Start with the [cart example](README.md#catch-a-missing-operation). It exercises the callable SDK, reference store and comparison engine. The [documentation index](docs/README.md) separates that path from controlled research experiments.

## Development setup

The package declares Python 3.11 or later. Local release checks used CPython 3.11.1 on Apple Silicon with uv 0.13.11. The optional telemetry dependency range is 3.11–3.15. Other interpreter versions remain unverified here.

```sh
uv sync --locked
uv run --locked ruff format .
uv run --locked ruff check .
uv run --locked pytest -v
uv run --locked --extra telemetry pytest -v
```

The core suite skips optional tests without their dependencies. Keep live providers disabled. Install only the extras needed for your change. Use `telemetry` for local trace projection, `yaml` for YAML configuration, `notebook` for Jupyter and `ml` for optional PyTorch work. See the [verification runbook](docs/verification_runbook.md) before running research workloads.

## Propose a change

Describe the user problem and expected behavior first. For a public API, evaluator or experimental change, discuss compatibility and the tradeoffs before implementation. Keep the pull request focused and include a small deterministic regression test. State which commands ran, which checks were skipped and what remains unknown. Credit substantive AI assistance accurately.

For packaging changes follow [installation](README.md#install-from-a-local-build) and run the [distribution checks](docs/release_review.md#distribution-checks). For a consumer change test the [public fixture](docs/consumer_ci.md). Keep the existing failure statuses and provide tests for isolation and incomplete evidence.

For empirical claims include the protocol, task split, seed, independent unit, denominators, exclusions and uncertainty. Separate scripted, cached, repeated and live observations. Preserve failed experiments and locked inputs. Explain any changes to metrics or eligibility. Record consequential decisions in the [architecture log](docs/architecture_decisions.md).

Use synthetic inputs in issues and pull requests. Keep credentials, comparison keys, private bundles, local paths, raw conversations and generated databases out of Git. Follow [private reporting guidance](SECURITY.md) for security issues.
