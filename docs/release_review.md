# Release review for 0.1.0

Milestone 7 assessment with a Milestone 8 update below. Publication is on hold. AI assistance was used for the audit, documentation and offline verification. See the Milestone 8 update for onboarding and private hosted results.

## First impressions

| Reader | What was clear | What got in the way | Change |
|---|---|---|---|
| Engineering manager | Concrete drift example and a broad technical scope | The old README said live effectiveness had yet to be measured despite the completed negative evaluation | Show a captured regression and link the [separate evidence cohorts](results.md) |
| Agent developer | A toolkit for testing Python agents | Installation required another page. The inventory walkthrough required understanding manifests, snapshots and replay before seeing a useful failure | Lead with the packaged cart, explain failure codes and keep controlled replay separate |
| Contributor | Testing and licensing were visible | Historical plans, prototype interfaces and current contracts competed for attention | Group tasks in the [index](README.md), keep the historical record and distinguish declared compatibility from tested environments |

The first example uses the reference as a passing control. It demonstrates a missing observation and an independent verdict. Neither the CLI nor the external result reader can diagnose arbitrary services. The controlled runtime, study manifests, training and frozen evaluation commands remain specialist interfaces.

## Security review and release decisions

**Hold public history pending review.** A read-only scan of reachable Git blobs, commits, tags and paths found six historical Python bytecode objects with absolute local paths. They occur in the ancestry of the local tracking ref `origin/main`. They are absent from the current index. At that checkpoint the remote had not been checked. See the subsequent remote verification below. Inspect the historical paths privately and decide whether to accept disclosure or publish a reviewed clean snapshot with provenance. Preserve the original history, research tag and evaluator privately. Rewriting shared history or changing an existing remote requires separate authorization.

The scan checked common credential patterns, environment and key files, private trace paths, databases, caches and distribution names. No other matching secret material was identified by these checks. Pattern checks cannot establish absence of secrets. Ignored research data was left in place. Inspect the exact public tree, all intended refs and both archives independently before publication. Never upload a whole working directory.

| Decision before 0.1.0 | Disposition |
|---|---|
| Packaging cache | Fixed the reproduced artifacts-directory failure. Make complete archive checks mandatory for the release candidate. |
| Package and CLI names | Require registry eligibility and ownership checks before publication. PyPI JSON returned 404 for driftguard-evals and 200 for driftguard at review. A missing project page does not reserve a name. Keep the distinct import and document the remaining console-script collision. Use a clean environment and stop on doctor failure. |
| Human onboarding | Complete the walkthrough below before claiming measured usability. Prefer one independent pass before release. Automated timings are insufficient. |
| Remote CI | Require a private hosted core build and consumer smoke test before promoting a verified CI integration. Defer required-gate claims until fork and enforcement checks pass. |
| Writer recovery | Documented manual recovery suffices for a local single writer. Defer automatic stale-lock reclamation. |
| Protected keys | Defer. Public fixtures carry no sensitive inputs. Scope and rotate keys in a separately reviewed trusted deployment. |
| Research | Defer further live evaluation, benchmark performance, learned training and causal claims. Preserve negative findings and all original evidence. |

### Consumer trust boundary

Trusted code pins the policy revision, evaluator, digest and wheel independently of the candidate. The launcher captures stdout, validates the data and writes a single base64 value. The grader receives it via an environment variable, checks run, attempt and head, then revalidates schema. No raw stdout is interpolated into a shell, Markdown or upload path. PR Python can still manipulate its runner, invoke workflow commands or forge job outputs. Matching metadata does not authenticate execution. No secret or privileged token belongs in that job. The local tests exercise malformed inputs, skipped prerequisites and status handling. Cancellation can prevent the final job entirely. Enforce an independently controlled workflow on the exact revision and verify missing checks block merging. See the [hosted checklist](consumer_ci.md#hosted-verification-still-required) and [GitHub security guidance](https://docs.github.com/en/actions/reference/security/secure-use).

### Distribution checks

With uv 0.13.11 a disposable checkout using `UV_CACHE_DIR=$PWD/artifacts/cache` produced a metadata-only wheel even with the output directory outside the checkout. An unexcluded cache produced a complete wheel. The unanchored artifacts exclusion matched a build ancestor. Anchoring it at the root and inside each included source tree restored modules while excluding nested artifact sentinels. Maintain the exclusions when adding source roots. Other excluded cache locations are outside this check. Keep release caches external. See [uv exclusion syntax](https://docs.astral.sh/uv/concepts/build-backend/#include-and-exclude-syntax).

From a locked development checkout, use a fresh output directory. The example checks both archive formats before installing each into an isolated environment.

```sh
out=$(mktemp -d)
uv build --out-dir "$out"
.venv/bin/python examples/check_distribution.py "$out"
.venv/bin/python examples/check_quickstart.py "$out"/*.whl
.venv/bin/python examples/check_quickstart.py "$out"/*.tar.gz
```

## Independent onboarding walkthrough

Use a clean terminal and checkout, Python 3.11 and uv. Record OS, Python and uv versions, network/cache conditions and start time. Follow only the [README](../README.md). Stop the timer when you can explain the regression from the report. Record setup errors, help needed, time to first failure and whether you expected exit 1. Then compare and play back the traces. Explain why playback returns 0 and what the missing call cannot prove. Save redacted observations, including abandoned attempts. Leave this result pending until a person completes it.

## Milestone 8 checklist

- [ ] Confirm maintainer identity, ownership, package name, version, Python range, repository URL, console script and namespace. Check [PyPI naming restrictions](https://pypi.org/help/#project-name). Get explicit authorization before registering or uploading.
- [ ] Check the existing origin and its visibility privately before creating any repository. Resolve the historical bytecode disclosure. Confirm the approved public history, research provenance and private security reporting channel.
- [ ] Review Apache-2.0 LICENSE and NOTICE attribution with the owner. Confirm the copyright holder, third-party terms and any redistribution notices. Core dependencies are separately installed. Review optional licenses in [observability](observability.md) and any bundled material against [Apache redistribution terms](https://www.apache.org/licenses/LICENSE-2.0#redistribution).
- [ ] With authorization, verify the intended private remote, hosted core matrix and consumer scenarios. Record branch rules, fork access, token scope, secret isolation, summary rendering, retention and cancellation behavior.
- [ ] Freeze the exact reviewed revision. Run offline tests, both clean installs, package inspection, SDK imports, example, privacy scans and independent onboarding. Generate SHA-256 checksums for the exact wheel and source archive and compare against the approved upload files.
- [ ] Prepare release notes from the changelog covering the namespace migration, tested platforms, public-only CI, negative results and open limitations. Reconcile version 0.1.0 and proposed tag v0.1.0 without moving research-v1.
- [ ] Obtain explicit public-release approval covering exact files, visibility, tag, GitHub release and PyPI publication. Verify publisher identity and least privilege. Only after authorization publish, verify index hashes, install from a clean environment and confirm release notes and links.

## Milestone 8 remote verification

The GitHub repository API reported `rishikdurvasula/DriftGuard` as public. The remote default branch main advertised `5f4a4dcbdb852e20cfd14ef0512ece5146c97daf`. Six historical bytecode files with personal paths are reachable from that commit. A clean export prevents their inclusion in a new repository. It cannot retract earlier exposure. Do not push the research branch, its tags, or a mirror. Keep the approved snapshot separate.

The [PyPI project endpoint](https://pypi.org/pypi/driftguard-evals/json) and [Simple Index](https://pypi.org/simple/driftguard-evals/) both returned 404 at review. These responses do not guarantee registration eligibility. Confirm publisher access and attribution before any upload. The proposed tag is `v0.1.0`. The developer completed the guided onboarding commands successfully. Completion time was unmeasured. Publication requires explicit approval.

The private hosted matrix passed core checks and clean installation from the wheel and source distribution on Linux and macOS. The first attempt stopped because setup-uv lacked the required uv archive checksum. Pinning setup-uv 10.4.2 kept checksum enforcement enabled. A second run exposed truncated bytecode on macOS. The isolated candidate interpreter now disables bytecode writes because its output file size limit also affects Python cache files. Both jobs retained the original tests. See the [consumer verification scope](consumer_ci.md#hosted-verification-still-required).
