# Changelog

## 0.1.0 — Unreleased

- Added callable Python regression tests, approved digest-pinned references and explicit failure codes.
- Moved imports to `driftguard_evals`. The CLI remains `driftguard`. Use a clean environment to avoid name collisions.
- Added invariant and operation comparisons, portable recording, playback, optional loopback telemetry and a locally verified public cart CI example.
- Added bounded pair diagnosis and an offline reader for external Sierra results. See the [evidence summary](docs/results.md) for limitations.
- Corrected wheel contents when a build cache lives under an artifacts directory.

- Added deterministic payment and inventory environments with semantic, schema, business-rule, and composed drift.
- Added a bounded agent runtime, snapshots, persistent episodic memory, and structured traces.
- Added matched regression trials, counterfactual diagnosis, held-out repair validation, reversible overlays, and an optional PyTorch memory trust policy.
- Added resumable JSON-manifest workflows, an SDK and CLI, and scripted CLI and notebook walkthroughs.
- Prepared source distributions, Apache 2.0 licensing, contributor documentation, and CI checks.

Live model validation, trust-policy training, and empirical results remain pending. The release candidate has yet to be published.
