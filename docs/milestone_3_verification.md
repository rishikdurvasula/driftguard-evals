# Milestone 3 · offline engineering verification

December 2026. Developer-directed, AI-assisted implementation of 1B, 2A and 3A. See [quickstart](getting_started.md) and [ADR-020](architecture_decisions.md).

## Integrity and migration

Before migration, both PyPI JSON and Simple endpoints returned 404 for driftguard-evals, including the normalized underscore spelling. No listing was found. Registration eligibility and future availability remain unknown. Local dependency metadata showed no driftguard_evals owner and only this checkout's prior driftguard CLI. Both unrelated distributions in the [audit](developer_experience_plan.md) supplied the old import. A clean install verifies that no legacy alias ships. Doctor checks namespace and console script providers, core versions and directory writability. Use a dedicated environment because other environments or PATH entries can still shadow a command.

The annotated research-v1 tag object is `824c851e6894c920317a9e52f7a6ad94ae7d8615`. It points to commit `a59d3f4a7edeb0c637e266dab5c5ad5c34c18e2c`. Both were unchanged before and after migration. Running code_digest from an isolated git archive of the tag reproduced `d74fdfb01140e97eed5fbd2d9cbd6a523a115c804f27f31a3bd3dad43bcd61c3`. The current source has its own digest. Use the tagged tree for historical verification.

A fresh scripted demo from that tag produced ten pairs with 100% baseline and 80% drifted success. The migrated report CLI read it. The migrated WorkflowRegistry validated the diagnosis envelope and DiagnosisReport round-tripped the payload byte for byte (SHA-256 `0b0d16e6dbe2b1d7038b3ba8ddc63c1bc85751157c1716bd313f23cfcd6ba9cc`). No locked evaluation was repeated.

## Automated walkthroughs

Apple M2, 16 GiB, macOS 15.1 arm64, CPython 3.11.1, uv 0.13.11. Seconds measured by [check_quickstart.py](../examples/check_quickstart.py) with a monotonic clock, separate temporary directory and fresh venv per run. Setup comprises doctor and init. Totals use unrounded measurements.

| Package and cache | Venv | Install | Doctor | Init | Approve | Pass | Regression | Total |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Wheel, cached offline | 0.014 | 0.081 | 0.661 | 0.168 | 0.167 | 0.152 | 0.152 | 1.395 |
| Source archive, cached offline | 0.011 | 0.094 | 0.627 | 0.142 | 0.149 | 0.154 | 0.145 | 1.323 |
| Wheel, fresh uv cache online | 0.046 | 0.988 | 0.683 | 0.158 | 0.152 | 0.152 | 0.299 | 2.478 |

Every passing run exited 0. Every regressed candidate exited 1 and showed the second cart.add missing. The tool identity for repeated calls is ambiguous. Additional post-timing assertions checked isolated import, SDK exports, absence of a legacy alias and JSON output. Timings start at environment creation with Python, uv and a local archive available. They exclude reading, acquiring the checkout, building archives and manual review. Human time to first useful report remains unmeasured.

Preliminary packaging checks caught a metadata-only wheel when uv built underneath the excluded artifacts directory. Keep UV_CACHE_DIR outside the repository for builds. A separate offline install initially lacked a cached pydantic-core wheel. Initial dependency acquisition requires network access or a populated cache. No model download is needed.

## Acceptance

- Locked dependency check, Ruff formatting, lint and whitespace checks passed. Complete pytest run passed 350 tests with four optional skips for two live Ollama and two Torch cases. The 329 pre-existing tests also passed immediately after namespace migration.
- The 21 new tests cover independent evaluation, success, loss, persistent failure, recovery, malformed or missing scores, operation ambiguity and missing evidence, invariant changes, mixed errors, exception privacy, CLI statuses, namespace conflict, missing and incompatible references, interrupted publication, stale digest, concurrent replacement, input isolation, corruption and key changes.
- Built both archives and checked metadata, license notices, template, import path, dependencies and private-file exclusions. Local installed-package checks passed. Remote CI was updated but has not run.
- Unsupported boundaries include async cancellation, multi-host locking and arbitrary external causal replay. Atomic publication requires a local filesystem supporting hard links and same-directory replacement. The writer lock covers reference execution and publication. The digest pin must come from a trusted source. An attacker controlling both local key and files can replace unpinned evidence.
