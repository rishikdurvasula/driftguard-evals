# Milestone 3 · first external regression

Historical AI-assisted proposal, December 2026. The developer selected 1B, 2A and 3A. See [current usage](getting_started.md) and [verification](milestone_3_verification.md). The goal is to test an existing Python function, keep grading independent and get an actionable exit status in under five minutes. Publication remains deferred.

## Onboarding audit

| Path | What a first-time engineer needs today |
|---|---|
| README scripted demo | Python 3.11+, uv, source checkout, locked sync, manifest path, writable root, run ID for report, and the difference between workflow completion and a passing gate. No model required. |
| SDK | Choose among workflow stages, load a manifest, build a registry, resolve relative inputs, choose an artifact directory and interpret RunSummary. The demo manifest is 328 lines and references eight checkout files. |
| Custom integration | The 84-line counter example teaches environment and evaluator factories, state/profile, tool definitions, handlers, scenario, scripted messages, registration and snapshots. AgentModel.complete delegates individual turns to the agent. A pre-existing agent that owns its loop lacks a direct function entry point. |
| External evidence | The tau reader already separates operations, provenance and independent rewards. It requires pinned Sierra results, participant identities, comparable tasks and trial metadata. Ordinary callables should need none of the Sierra format. |
| Regression and archive | PairEvidence distinguishes new losses, violated invariants and incomplete checks. align_operations accepts canonical events. ExperimentArchive stores research reports and trial artifacts with a SQLite index and recovery. A simple suite needs a small approved reference and explicit completeness rules. |
| Packaging | uv_build packages driftguard and its console entry point. Only Pydantic is directly required. Examples and benchmark files are source assets. The distribution checker hardcodes archive prefixes and import paths. Rename work must cover the lockfile, checker, metadata lookups, docs and installation tests. |

**Measured current path.** One Apple Silicon run, uv 0.13.11 and CPython 3.13.5. Built a local wheel offline, inspected all 87 entries (package and dist-info only), then worked from a fresh directory under /private/tmp. Timed subprocesses with a monotonic clock. Creating the venv took 0.063 s. Offline dependency resolution failed with an incomplete cache. A network-enabled local-wheel install in the empty venv took 0.699 s, including Pydantic 2.14.4 and transitive dependencies. Isolated import resolved inside site-packages. Running the checkout's scripted manifest via the installed CLI took 1.182 s. Exporting JSON took 0.209 s. Both exited 0 even though the ten-pair report showed 100% baseline, 80% drifted and critical severity. These samples exclude checkout, wheel build, reading, setup and retry time. The proposed quickstart has no measured timing.

## Decision 1 · identity

The distribution is the name a package installer resolves. The import is the directory Python loads. The console script is a separately installed executable. Different distributions can overwrite the same import files.

PyPI JSON and Simple index checks on 2026-12-17, with SHA-256 checked wheel directory inspection in memory only for the two occupied names.

| Distribution | Result |
|---|---|
| [driftguard](https://pypi.org/project/driftguard/) | 200, version 0.1.6, imports driftguard |
| [driftguard-ai](https://pypi.org/project/driftguard-ai/) | 200, version 0.2.1, imports driftguard, installs driftguard-mcp and driftguard-benchmark |
| [driftguard-agent](https://pypi.org/pypi/driftguard-agent/json) | 404 on both endpoints. Sounds like an agent implementation. |
| [driftguard-evals](https://pypi.org/pypi/driftguard-evals/json) | 404 on both endpoints. Describes the evaluation use case. |

A 404 means no public listing was found. It cannot confirm upload eligibility, reservation status or future availability. Recheck before release. [Charmbytes/DriftGuard](https://github.com/Charmbytes/DriftGuard) also tests agent behavior. Use the repository owner and agent regression description in discovery docs.

- **1A recommended.** DriftGuard project, driftguard-evals distribution, driftguard imports and CLI in a dedicated environment. Retains research scripts. Document the collision prominently, check installed providers in doctor and fail closed for conflicting ownership. A post-install check cannot prevent an overwrite. Check the target environment before installing.
- **1B.** Same distribution and CLI, migrate imports to driftguard_evals. Safer co-installation, larger migration for all existing callers. Offer a migration guide and retain a separately isolated legacy checkout. A compatibility alias would reintroduce the collision.

## Decision 2 · callable boundary

- **2A recommended.** Plain synchronous functions plus Case, Result, Verdict and Suite data records. Reuse the suite from CLI and Python. The caller owns clients, state isolation, retries and timeouts. Return extra evidence only when available.
- **2B.** One callback returns a completed observation with its score. Convenient for already graded systems, but couples agent and grader and makes accidental self-grading easier. Keep the existing import path for those systems.
- **2C.** A protocol object with setup, execute and teardown. Supports expensive fixtures but imposes lifecycle and state-reset obligations. Closures and ordinary Python context managers cover the initial use case.

Proposed syntax only, updated for 1B. The example uses a real in-memory cart mutation and independently reads the resulting quantity. Each invocation starts from an empty cart.

```python
from driftguard_evals.sdk import Case, Result, Suite, Verdict, baseline, test


def add_cart(data, count):
    cart = []
    operations = []

    def add():
        cart.append(data["sku"])
        operations.append("cart.add")

    for _ in range(count):
        add()
    return Result(output=len(cart), operations=operations)


def reference(data):
    return add_cart(data, data["quantity"])


def candidate(data):
    return add_cart(data, 1)


def grade(case, result):
    return Verdict(passed=result.output == case.expected)


suite = Suite(
    id="cart",
    evaluator=grade,
    evaluator_revision="quantity-v1",
    cases=[Case(id="two", input={"sku": "A", "quantity": 2}, expected=2)],
)
# Separate approval and test actions
baseline(suite, reference, revision="v1", approve=True)
report = test(suite, candidate, revision="v2")
```

Only the input copy goes to the agent. Preserve a separate copy for the evaluator. The SDK may wrap a JSON-compatible scalar as Result(output=value). A bare operation label is an observed call only. Accept richer records with actor, name, call ID, status and optional arguments, response or state digests. Preserve unknown execution status, repeated-call ambiguity, unobserved operations (None) and observed empty operations ([]). Compare per actor using align_operations. Grade optional named invariants independently, including state checks. Require explicit boolean verdicts and every declared required observation. Reject duplicate cases, malformed outputs, NaN, awaitables and empty suites. Report agent and evaluator exceptions by stage and safe category. Never turn an exception into a scored task loss. Defer async until cancellation, concurrency limits and event-loop ownership are specified. No embedded runner, global registry or synthetic replay.

## Decision 3 · trusted reference and gate

- **3A recommended.** Portable, versioned, private local JSON snapshots under .driftguard/baselines/<suite>/ with immutable digest filenames and a current pointer. Easy to inspect and pin in CI, with explicit locking and retention work.
- **3B.** Extend the research archive with baseline tables and transactions. Better concurrent lookup and historical queries, with migrations and unnecessary research dependencies for a small suite.

Store format version, suite and stable case IDs, fingerprints of inputs, expectations, required evidence, evaluator revision, seed policy and execution limits, reference revision, verdicts, invariant outcomes and safe operation summaries. Keep agent revision outside the matching key. Use keyed digests for sensitive comparison fields with a separately provisioned private key. Missing keys invalidate required comparisons. Keep raw prompts, outputs, secrets, state and arguments out of snapshots and reports. Restrict local permissions, ignore generated private data in Git and validate path-safe IDs. A digest verifies integrity against a trusted pin. It does not authenticate an attacker-controlled pointer.

Only baseline can write. Validate all cases, require complete passing references and display the summary before explicit approval. For replacement require --replace with the current full digest and renewed approval. Under an exclusive lock recheck that digest, persist a verified temporary snapshot, atomically publish the snapshot then replace the pointer. Failed writes leave the previous pointer usable. Retain old snapshots. Reject implicit replacement, including concurrent stale writers. Test is read-only for baselines. CI consumes a separately trusted read-only snapshot and expected digest. Never approve from a candidate job.

## CLI and quickstart

Proposed commands after an approved build. Install a local wheel into a clean activated environment before publication. Use an empty directory with no checkout, credentials or optional services. The template ships in the wheel.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install /absolute/path/to/local-wheel.whl
driftguard doctor
driftguard init
driftguard baseline --agent reference --revision v1 --approve
driftguard test --agent reference --revision v1
driftguard test --agent candidate --revision v2
echo $?
```

Substitute the actual wheel path. Doctor checks Python, package ownership, entry point, writable storage and optional capabilities without loading suite code or contacting services. Init creates a trusted local suite.py and ignore rules without overwriting files. Baseline and test import that file as Python code only on explicit invocation. Support --suite PATH and --format json. Never import arbitrary code from baseline data.

| Exit | Gate contract |
|---|---|
| 0 | Every required case matched, ran, was fully evaluated and had no new loss or required violation. Optional unavailable evidence is visible. |
| 1 | Fully evaluated new task failure or required invariant loss. Behavior changes alone are advisory unless explicitly graded. |
| 2 | Invalid suite, missing, corrupt or incompatible baseline, unknown agent, refused replacement or invalid arguments. |
| 3 | Agent, evaluator or infrastructure failure, incomplete required evidence, missing runtime result or zero evaluated cases after dispatch. |

Preflight 2 prevents dispatch. Runtime 3 takes precedence over 1, preserving any observed regressions in the report. Existing research commands retain their current status semantics. Keep baseline distinct from baselines. Future diff can compare compatible saved reports. Replay needs restorable state and deterministic inputs. Existing diagnose remains available for eligible research manifests, including bounded pairwise analysis. Any external diagnosis requires controlled interventions. Future verify needs an explicit verification contract. Add no empty commands.

### Proposed rendering

```text
FAIL cart/two   v1 PASS → v2 FAIL   quantity mismatch
Assistant call 2 missing · cart.add · repeated calls make identity ambiguous
Invariants unavailable (optional)   Execution errors none
Diagnosis unavailable · no restorable state or intervention
1 matched / 1 expected   1 new failure   exit 1
```

```json
{"schema_version":1,"suite":"cart","exit_code":1,"expected":1,"matched":1,"cases":[{"id":"two","reference":"pass","candidate":"fail","first_difference":{"actor":"assistant","position":2,"change":"removed","tool":"cart.add","ambiguous":true},"violations":[],"errors":[],"missing":["optional_invariants"],"diagnosis":"unavailable_no_replay"}]}
```

Use allowlisted tool labels and reason codes. Suppress arbitrary exception strings, identifiers carrying personal data and conversation content. Machine mode emits one JSON document on stdout, diagnostics on stderr. An evaluator timeout shows candidate unscored, stage evaluator, error timeout, missing verdict, exit 3. A required no_duplicate_write transition from true to false shows a violation even with a passing task. Neither report asserts causation.

## Implementation order and acceptance

1. **Distribution and compatibility.** Build wheel and sdist. Install each in independent fresh environments outside the repository on Python 3.11 and a newer interpreter. Check import origin, installed metadata, console entry point, collisions and dependency tree. Require only Pydantic directly. Verify no examples depend on checkout paths, torch, Ollama, API keys, downloads of models or tau2.
2. **Contracts and matching.** Run plain synchronous functions with isolated inputs. Test A/A, omitted second call, changed argument, duplicate ID, missing required state, optional absent tools, invariant loss, nonboolean grade, async rejection and exceptions in both stages. Check complete denominators and independent expected values.
3. **Persistence and gates.** Test create, explicit approval, rejected failed reference, intentional replacement, stale digest, concurrent writer, interrupted publish, corrupt file, missing baseline and changed grader. Compare pointer and snapshot bytes before and after every candidate run. Assert codes 0/1/2/3 and mixed failure precedence.
4. **CLI and reporting.** Exercise all four commands through subprocesses. Check init refusal on existing files, doctor without credentials, terminal snapshots, JSON schema and stdout isolation. Inject sentinel secrets into arguments, responses and errors and check reports, persisted data and logs.
5. **Timed walkthrough and preservation.** Use three fresh directories, record hardware, OS, Python, installer, network and cache condition. Start wall clock at first setup instruction with Python installed. Record venv and install time, setup through doctor and init, baseline approval, passing execution and failing execution separately. Stop when the first actionable loss and exit 1 are visible. Include reading, retries and manual steps in total. Require each clean run under 300 seconds. Report warm reruns separately. Run Ruff, full offline pytest, existing research CLI demo and historical archive reads. Keep replay, intervention, repair, trust, tau import and historical schema tests green without rerunning locked studies.

## Interview notes

- **Why separate the evaluator?** An agent can report success after adding one item. Checking the resulting cart against an independent expectation exposes the lost unit.
- **Why block incomplete runs?** Dropping a timed-out case changes the denominator and can hide a regression. An operational exit preserves the uncertainty.
- **Why retain immutable baselines?** Automatic replacement after a failure would normalize the bug. Approved snapshots and digest checks make the comparison reproducible and prevent stale approvals.
