# Reporting security issues

Please keep suspected vulnerabilities private. Use **Security → Report a vulnerability** on the hosting repository if enabled. If unavailable, request a private contact channel from the maintainer without posting technical details. A monitored private channel must be confirmed before public release.

Include the revision, operating system, Python version, expected boundary and a minimal synthetic example. Redact secrets and local paths. Do not attach raw traces, private sidecars, comparison keys or unreviewed archives. If credentials were exposed, revoke them through the provider.

## Trust boundaries

- Local Python suites, evaluators and adapters execute code. Review them before use. A verified baseline digest cannot protect an evaluator loaded from an untrusted module.
- Keep baseline stores and private research bundles outside shared workspaces. Trace fingerprints and public labels can reveal correlations. Inspect exported content before sharing.
- Counterfactual replay requires isolated effects and restorable state. Never point a reproduction at production tools.
- The [consumer example](docs/consumer_ci.md) accepts public data only. A candidate can control its own runner, stdout and job outputs. Never provide credentials or rely solely on a check name.
- Local telemetry is explicit. A process listening on the loopback endpoint could forward data. Verify the receiver before enabling delivery.

No public release has been verified. Follow the [release review](docs/release_review.md) for pending work.
