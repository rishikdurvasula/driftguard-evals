# Consumer CI for the public cart fixture

This reusable workflow grades one public answer on GitHub-hosted Ubuntu. Private same-repository pull requests passed the correct answer and blocked the missing operation. A private macOS variant repeated the checks with only the runner label changed. Fork behavior and merge protection remain unverified. Use this as an advisory example until the checklist below passes.

## Connect a consumer repository

1. Build a reviewed DriftGuard checkout with `uv build`. Check the wheel independently, including its origin and SHA-256. The workflow expects the core `driftguard_evals-0.1.0-py3-none-any.whl` under `approved/` in the consumer's trusted policy commit. No registry release is required. Keep the wheel out of this source repository.
2. Copy [examples/consumer](../examples/consumer/) into the consumer's `ci/` directory. Keep the fixed paths. The policy comprises these scripts, hash-locked requirements, evaluator, baseline and wheel. Review all of them together, exclude caches and links, then pin the full consumer commit. The template contains public data only.
3. Start with `ci/cart/candidate.py` copied to the consumer repository root as `candidate.py`. Substitute `ci/cart/regressed.py` to exercise failure. This standalone program reads the public SKU and quantity on stdin and emits one JSON object on stdout. It must work with the hosted runner's system Python 3 and standard library.
4. Configure the following caller through an independently protected workflow. Replace placeholders with reviewed values. Pin the reusable workflow to its own published Git commit. The workflow and consumer policy have different pins.

```yaml
name: Public cart regression
on: pull_request
permissions:
  contents: read
jobs:
  cart:
    uses: OWNER/REPO/.github/workflows/consumer.yml@<workflow-commit-sha>
    with:
      policy-sha: "<consumer-policy-commit-sha>"
      expected-digest: "92c11874fc18df782397c7a7f71abbcb34cf5e96e61b734a537820d85266e771"
      wheel-sha256: "<independently-approved-wheel-sha256>"
      upload-report: false
```

Never derive these inputs from PR files. Suite, root, agent, evaluator and evidence requirements are fixed by the reviewed policy. A policy update requires separate review of the implementation, baseline, package and caller pins. The included `public-cart-v1` evaluator checks the ordered cart against two copies of A and requires the `exact_cart` invariant and operation observations.

## Establish a reference

In a trusted environment with the reviewed wheel installed, run from the consumer root against a new directory.

```sh
python ci/approve.py --approve new-reference
```

This invokes SDK baseline approval using the independent reference callable. Verify the printed digest, review the snapshot and pointer, then promote the reviewed directory to `ci/cart/reference` in a separate policy revision. The workflow never approves or replaces a baseline. Both trusted jobs stage fresh private working copies, derive the fixture key and verify the SHA-256 and MAC through the existing store. They compare the known reference against itself using the installed CLI to check case, evaluator and requirement compatibility.

The public 32-byte key is SHA-256 of the UTF-8 string `driftguard/public/cart/v1`. Anyone can reproduce its MAC. It provides reproducibility only. Authenticity depends on independently reviewed pins. Do not use this template for protected evidence. A future protected mode would need scoped, stable keys confined to trusted graders, key identity checks and explicit reapproval on rotation. A missing or mismatched required key must block comparison with code 3.

## Boundaries and evidence

- **Preflight** verifies the checkout SHA and wheel hash before installing the pinned package and hashed dependencies in a fresh Python 3.11 environment. No PR Python is loaded.
- **Candidate** runs separately with a ten-second child timeout, empty child environment and a temporary directory. A standalone program receives `{"sku":"A","quantity":2}`. An example response is `{"output":["A","A"],"operations":["cart.add","cart.add"]}`. Only a bounded base64 job output crosses to the grader. The launcher rejects symlink scripts and source over 64 KiB. No archive is accepted.
- **Grading** uses a fresh policy checkout, repeats verification and requires successful prerequisites. The direct job output must match the current run ID, attempt and PR head. This detects accidental stale data. The candidate can forge its own response and metadata. The grader accepts at most 8 KiB of decoded UTF-8 JSON, unique keys and up to 16 entries per list from the fixed vocabulary. Unknown fields, commands, paths and executable formats are rejected. Absent or null operations remain missing. The trusted adapter supplies validated data to `driftguard test --expected-digest … --format json`. The CLI independently grades the returned items. Operation labels are self-reported. Actual dispatch, state changes and execution history remain unverified.

The fixture is public and can be hardcoded. No private prompts, credentials or production keys belong anywhere in this workflow. The candidate can inspect public checkout files, access the network, tamper with its own job and emit its own logs. Process restrictions are defense in depth. Trust depends on disposable separate jobs, a protected caller and a trusted grader that never checks out the PR. No shared dependency cache, inherited secrets, telemetry or candidate artifact downloads are used.

## Results

| Code | Meaning |
|---|---|
| 0 | Complete comparison with no new regression |
| 1 | Confirmed regression or new invariant violation |
| 2 | Invalid configuration, missing or incompatible reference |
| 3 | Failed execution, malformed or incomplete evidence, or missing result |

The grading job writes a Markdown summary and deterministic `report.json` with allowlisted identifiers, revisions, counts, first differing operation ordinal when available, coverage and status. Only this exact JSON file can be uploaded, by explicit opt-in for seven days. Never upload the reference directory, arbitrary logs, keys, raw answers or traces. Outputs are `exit-code`, `gate-status` and optional `artifact-id`. Treat absent outputs or job failure as blocking. A setup failure or cancellation can prevent report generation. Rerun the entire workflow after a failed attempt because a previous attempt's answer is invalid.

## Hosted verification still required

- [x] Verify private same-repository PRs on Linux and macOS with pinned workflows, policy revisions and wheel hashes. The correct answer returned 0. The regression returned 1 even after successful upload. Each archive contained only report.json with seven-day expiry metadata.
- [ ] Exercise actual fork PRs. Confirm token permissions, secret withholding and checkout behavior under the target repository settings.
- [ ] Verify fresh hosted job machines, checkout identities, disabled caches, dependency pins, valid job output handoff and stale or forged input rejection.
- [ ] Verify all four exit codes, summaries, opt-in report contents and seven-day expiry. Check that upload success cannot hide failure.
- [ ] Try workflow removal, replacement, renamed checks, PR policy changes and superseded head commits. Require an independently controlled workflow or equivalent external enforcement on the exact revision.
- [ ] Confirm branch protection blocks failed, skipped, cancelled or absent gates. Verify cancellation during each job, timeouts and reruns. Do not enable merge queues without separate event support.

Review GitHub's [security guidance](https://docs.github.com/en/actions/reference/security/secure-use), [fork behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request), and [organization ruleset example](https://docs.github.com/en/code-security/how-tos/secure-at-scale/configure-organization-security/configure-specific-tools/enforce-dependency-review). If independent enforcement is unavailable, keep this workflow advisory.
