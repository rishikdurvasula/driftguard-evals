# Milestone 6 proposal · consumer regression checks

Historical proposal. The developer approved 1A, 2A and 3A. See the [implemented contract](consumer_ci.md) for fixed fixture paths, package provisioning and hosted verification limits.

AI-assisted design for review against b18d2fe. No consumer commands or GitHub-hosted checks have run. The first target is a public, deterministic shopping-cart contract on standard GitHub-hosted Ubuntu with Python 3.11. No model, research runtime configuration or package publication is required.

## Existing surface

- `.github/workflows/ci.yml` checks DriftGuard itself on Ubuntu and macOS with locked uv, formatting, lint, offline tests, distributions and installed quickstarts. `optional-ml.yml` is manual. Both request contents read. Neither supplies a consumer trust policy. Keep them separate.
- `product_cli._load` prepends the suite directory and executes Python before `callable_suite.test` reads the store. The suite owns the evaluator and agent. Importing a PR suite, even after checking a file digest, hands control to the PR. A Python subprocess under the same account can also change runner files or leave processes behind.
- `sdk.test` checks the digest, evaluator revision, keyed case manifest, invariant and operation requirements. It uses the existing grader and operation alignment. New invariant violations can gate even with a passing verdict. Errors take precedence. Keep this logic and the local CLI unchanged. A revision label alone cannot validate evaluator source.
- `references.Store` reads ROOT/baselines/SUITE/current.json, DIGEST.json and comparison.key. SHA-256 covers the envelope and HMAC authenticates the snapshot. Only explicit approval and replacement write a baseline. Portable recording defaults to the store key, with a separate SDK trace key possible. Trace differences across keys cannot establish protected equality.
- `Report` already has case outcomes, behavior, errors and revisions. Render a restricted view. Avoid publishing arbitrary CLI output. Recording, replay and Milestone 5 delivery are outside the gate.

## Three choices

1. **Recommended A · pinned reusable workflow.** Three jobs and their permissions live in one reviewed definition. A composite (B) packages steps in one job and needs a separate consumer isolation design. Documented CLI YAML (C) is smallest for trusted code but duplicates that orchestration per consumer. See [reusable workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows) and [composites](https://docs.github.com/en/actions/tutorials/create-actions/create-a-composite-action).
2. **Recommended A · isolated public black-box evaluation.** A disposable candidate job returns bounded public answers to a separate trusted grader. It costs two extra jobs and only supports declared public contracts. B limits execution to explicitly reviewed trusted commits using the existing in-process suite. B supports arbitrary local callables but cannot safely gate unreviewed Python.
3. **Recommended A · public fixture only initially.** Derive a reproducible public test key as described below. B adds protected-key provisioning and lifecycle tests now, expanding deployment requirements and leaving secretless forks blocked on protected checks.

## Proposed consumer call

Illustrative YAML only. Replace all angle-bracket values through trusted review. The caller itself must be enforced independently of the PR. A mutable PR workflow can simply remove this call or spoof a check name.

```yaml
name: Required cart regression
on: pull_request
permissions:
  contents: read
jobs:
  regression:
    uses: OWNER/REPO/.github/workflows/consumer.yml@<FULL_REVIEWED_COMMIT_SHA>
    with:
      suite: ci/cart/suite.py
      root: ci/cart/reference
      expected-digest: "<APPROVED_64_HEX_DIGEST>"
      policy-sha: "<FULL_TRUSTED_CONSUMER_COMMIT_SHA>"
      agent: candidate
      upload-report: true
```

Require suite, root, expected-digest and policy-sha. Agent defaults to candidate. Upload-report defaults to false. Suite and root refer only to the trusted consumer checkout. The agent names a function in the trusted adapter that returns a validated candidate Result. The adapter is responsible for matching public case inputs to answers. The candidate entrypoint is a fixed consumer path, for example ci/cart/candidate.py. Derive revision from the PR head SHA, never a PR label. Reject unsupported events, malformed identifiers, traversal, symlinks and paths escaping the policy tree. Outputs are exit-code, gate-status, verified baseline-digest and optional artifact-id. Job success remains authoritative if outputs are absent.

### Trust and execution sequence

1. Require an independently enforced [organization ruleset workflow](https://docs.github.com/en/code-security/how-tos/secure-at-scale/configure-organization-security/configure-specific-tools/enforce-dependency-review) where available. Protect the source, workflow pins, baseline and evaluator with designated review and restricted bypass. Pin the policy commit and digest in that enforced caller. Verify repository eligibility and actual bypass behavior. Without independent enforcement, advertise advisory status only or require a separate maintainer-controlled check on the exact head before merge. Retest changed heads. Merge queues need separate event support before use.
2. Use [full commit pins](https://docs.github.com/en/actions/reference/security/secure-use) for every action and workflow. Set [permissions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions) to contents read only. No inheritance of secrets, write token, OIDC, privileged environment, caches, shared workspace or self-hosted runner. Never execute the PR via pull_request_target. Verify [fork settings](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request) explicitly, including private repositories. Limit the first example to public data and repositories with no sensitive PR-accessible secrets. A gate cannot secure unrelated workflows.
3. Run a trusted preflight first using the installation and policy checks in steps 4–5. Fail before starting candidate Python on invalid configuration. Pass only a validated status and public case inputs. On success start the candidate job on a fresh standard [hosted VM](https://docs.github.com/en/actions/reference/runners/github-hosted-runners). [Check out](https://github.com/actions/checkout) the event head SHA with persist-credentials false and no submodules. No policy key, secrets or privileged resources. Supply only public inputs from the pinned contract. Run the fixture with a timeout and capture stdout and stderr without echoing them. The job remains hostile, including its logs, environment files, success flag and outputs. Network access is possible. Never send private cases. Bound the [job output](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/pass-job-outputs) to a single encoded public answer envelope. No file transfers, pickle or arbitrary artifact extraction.
4. On another clean hosted VM, run grading even on upstream failure, with cancellation remaining blocking. Never check out the PR. Fetch the consumer policy tree at policy-sha, including evaluator imports, dependencies, suite and snapshot. Install an approved core wheel in a fresh venv using [setup-python](https://github.com/actions/setup-python) with an explicit reviewed 3.11 patch. Pin wheel location, version and SHA-256 plus dependency hashes in the protected policy. Prefer a reviewed wheel from trusted storage or a local wheelhouse for offline tests. No PR build or dependency file. Missing approved distribution blocks deployment.
5. Resolve and validate the trusted policy first. Verify independently pinned digest against both pointer and snapshot bytes, validate the MAC through Store.read and pass the digest again to test. Stage only the approved files in a disposable root. No baseline command here. Check bytes before and after. Replacement is a separate maintainer action using baseline --approve --replace OLD_DIGEST followed by review of the new policy commit and independent digest pin.
6. Treat the candidate output as data via an environment variable, never shell source. Bound size before decoding (proposed 8 KiB), depth, counts, keys and scalar lengths. Reject duplicates, unknown cases, missing cases, invalid encoding and nonfinite values. Only public item enums and operation enums are allowed for cart. No paths, status claims, expected outputs, evaluator names, marks or verdicts. Malformed or absent answers and failed candidate jobs yield 3. A valid answer lacking required operations reaches the normal missing-evidence path. A candidate can hardcode answers or fabricate operations. Grading proves behavior of the submitted answer only. Require independently observed evidence for actual side effects or return 3 if mandatory.
7. Execute the trusted suite using the ordinary command below in the clean grader. Only the adapter reads validated answers. The same contract and grader run locally. Gate job must fail closed if skipped, cancelled or missing its result. Test that the required workflow cannot succeed by skipping grading.

```sh
driftguard test --suite "$SUITE" --root "$ROOT" --agent "$AGENT" \
  --revision "$HEAD_SHA" --expected-digest "$DIGEST" --format json
```

Preflight and grading reuse one policy checker on separate machines. Revalidate from the same immutable pins in grading. If preflight failed, the final job reports its trusted status without running the suite. An unexplained skip or absent status is operational failure 3.

### Keys and evidence

- Public fixture only. Derive the same 32 bytes from SHA-256 of a documented versioned public domain string in the fixture preparation and grading utilities. Use the existing store with that test key provisioned before approval. Anyone can reproduce its MAC. Authenticity relies on the external digest and policy pins. Never downgrade protected suites to this mode.
- Protected extension. Provision a stable random 32-byte key per suite and trust domain only in an authorized trusted grader, through a [named secret](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets). Use a temporary private file with restrictive permissions and cleanup. Never forward it to candidate code. Rotation requires fresh approval and pinning. Forks without access can run the public fixture. A required protected check remains incomplete until separately verified.
- Missing snapshot, digest mismatch, incompatible policy or corrupt authenticated storage yields 2. Missing, malformed or wrong provisioned key for otherwise pinned bytes yields 3 at CI preflight. A mandatory protected comparison across different trace keys also yields 3. The current Store groups read errors under ValueError. Distinguish checked conditions in the wrapper, without parsing error strings or changing CLI behavior. Use a separately trusted key identifier for protected mode to disambiguate wrong keys from corrupt MACs.

### Reporting and exit

Preserve the CLI status before shell error handling. Capture JSON privately. For CLI error envelopes retain only the validated exit code and a fixed category, dropping message. For scored reports use cases[].behavior by actor and first_divergence, flagging ambiguous alignments. Emit allowlisted schema v1 JSON and a [job summary](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands#adding-a-job-summary) using only validated identifiers, digest, revisions, counts, case outcomes, new and persistent failures, improvements, invariant violations, first observable difference by ordinal/category when known, operational categories, missing evidence and final gate. Mark unavailable fields explicitly. Suppress exception strings, dynamic operation names, raw values, fingerprints and runner commands. Never copy free-form candidate text. Validate status against the report. Missing or inconsistent reports fail closed.

Use [upload-artifact](https://github.com/actions/upload-artifact) only for the exact sanitized JSON file from the grader when requested, including on failures. Unique run/attempt name, seven-day retention, no hidden files or directory globs. Keep portable trace upload disabled in v1. Any future opt-in needs separate privacy review. No keys, sidecars, stores or raw reports. Finish with the captured numeric exit code. GitHub displays pass/fail, with numeric status in summary and outputs. A reporting failure must never turn a failing comparison green. Surface infrastructure failures separately. Optional telemetry never determines the gate.

## Acceptance matrix and proposed commits

| Local fixture or inspection | Required result |
|---|---|
| Fresh venv, hash-pinned wheel, no source checkout, wrong hash | Correct version and CLI ownership, wrong hash blocked |
| Two cart additions, one addition | 0 preserved, 1 regression with first observable difference |
| Invalid config, missing baseline, changed evaluator, wrong digest | 2 before grading |
| Candidate raises, times out or sends malformed answers | 3 operational failure |
| Required operations absent, required key missing or different | 3 incomplete, no public fallback |
| PR shadows baseline, evaluator, digest or package | Shadows ignored, regression remains 1. Changed approved bytes fail 2 |
| Repeated runs in separate roots, immutable snapshot | Same outcomes and unchanged files, no writer |
| Mixed outcomes, sentinel strings, command injection markers | Errors dominate, no raw content or executable text in summary or JSON |
| Existing CLI, SDK, distribution and historical tests | Same results with no new core dependency |

After a repository exists, exercise real same-repository and fork PRs, permissions and secret absence, pinned downloads, fresh job separation, hostile outputs, workflow replacement, renamed or skipped checks, cancellation, updated heads, required-rule enforcement, numeric outputs, summaries and artifact contents/retention. Verify all four exits on hosted runners. Local shell and schema tests cannot establish GitHub enforcement.

1. **Fixture and policy preflight** — proposed `examples/consumer/cart/`, `examples/consumer/check_policy.py` and integration tests for pins, provisioning and mutation.
2. **Trusted adapter and reporting** — proposed `examples/consumer/grade.py`, bounded contract validation, sanitized renderer and subprocess tests. Reuse the installed CLI. Standard library only.
3. **Workflow and consumer guide** — proposed `.github/workflows/consumer.yml`, `docs/consumer_ci.md`, example caller, acceptance checklist and progress updates. Pin reviewed actions at implementation time. No JavaScript, containers, runtime service or new Python dependency.

All proposed files and commands above remain subject to implementation approval.
