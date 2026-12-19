# DriftGuard 0.1.0

Proposed tag `v0.1.0`. This document describes a release candidate. Publication requires separate approval.

DriftGuard runs regression checks on synchronous Python agents. Approve a reference, compare a candidate against independent assertions and inspect the first observable difference in a recorded execution. The [local cart example](../README.md) needs no model or API key.

## Included

- Callable suites, immutable reference snapshots, invariant checks and explicit statuses for regression, invalid configuration and missing evidence.
- Portable recording, comparison and playback. Optional OpenTelemetry projection with OpenInference attributes and explicit loopback submission.
- A reusable GitHub workflow for a bounded public cart contract. Private same-repository checks passed the correct answer and rejected the regression on Linux and macOS. The macOS check used a private runner variant. Fork safety and merge enforcement remain unverified.
- Controlled research environments with counterfactual memory tests, repair screening, validation and rollback. These require reproducible state and isolated tool effects.

## Compatibility and evidence

The distribution is `driftguard-evals`, the import is `driftguard_evals`, and the command is `driftguard`. Use a fresh environment to avoid conflicts with unrelated packages. Python 3.11+ is declared. Local verification used CPython 3.11.1 on Apple Silicon. The optional telemetry dependency range is Python 3.11–3.15.

In the [locked live study](results.md), precision was 3/3, recall 3/8 and F1 54.5%. All drifted comparators achieved 18/24 successes. No recovery advantage was demonstrated. Screening found two unintended regressions and no repair family was accepted. Scripted improvements and a custom Sierra integration check establish engineering behavior only. No official benchmark score or production suitability is claimed.

Rishik Durvasula directed development with AI assistance in implementation, testing and documentation. The source snapshot preserves the research record and excludes the original Git history. See the [release review](release_review.md) for outstanding checks.
