# Test an existing Python agent

Use Python 3.11+ and uv. From the checkout, build a local wheel and install it in a new directory. These POSIX commands keep the build cache outside the checkout. Initial installation needs internet access unless dependencies are cached. No model, service or API key is needed.

```sh
project="$PWD"
demo=$(mktemp -d)
export UV_CACHE_DIR="$demo/cache"
uv build --out-dir "$demo/dist"
uv run --locked python examples/check_distribution.py "$demo/dist"
cd "$demo"
uv venv --python 3.11 .venv
. .venv/bin/activate
uv pip install "$demo"/dist/*.whl
driftguard doctor
driftguard init
cat suite.py
driftguard baseline --agent reference --revision v1 --approve
driftguard test --agent reference --revision v1
driftguard test --agent candidate --revision v2
echo $?
```

The last test intentionally exits 1. The reference adds two items. The candidate adds one. Both operate on fresh lists. The evaluator checks the actual cart against the expected contents. The report shows the missing second cart.add and flags repeated calls as ambiguous. To get JSON, append `--format json` to the test command.

The distribution is **driftguard-evals**, the Python package is **driftguard_evals**, and the command is **driftguard**. Use a fresh environment and change existing imports from `driftguard.sdk` to `driftguard_evals.sdk`. There is no legacy alias. Do not install the unrelated driftguard distribution.

## Connect your function

Replace the functions in the generated suite with synchronous callables. Return a JSON-compatible output or a Result. The independent evaluator receives a copy of the case and the result. Return an explicit Verdict. From the demo directory, this uses the reference you just approved.

```python
from driftguard_evals.sdk import test
from suite import suite, candidate

report = test(suite, candidate, revision="v2")
print(report.text())
raise SystemExit(report.exit_code)
```

A minimal standalone suite can also be used directly in Python.

```python
from driftguard_evals.sdk import Case, Result, Suite, Verdict, baseline, test


def reference(data):
    return Result(output=data["units"] * 10, operations=["convert"])


def candidate(data):
    return data["units"]


def grade(case, result):
    return Verdict(
        passed=result.output == case.expected,
        invariants={"positive": result.output > 0},
    )


suite = Suite(
    id="units",
    evaluator=grade,
    evaluator_revision="grade-v1",
    cases=[Case(id="packs", input={"units": 2}, expected=20)],
    required_invariants=["positive"],
)

# Run once when explicitly approving a reference
digest = baseline(suite, reference, revision="v1", approve=True)
report = test(suite, candidate, revision="v2", expected_digest=digest)
print(report.model_dump_json())
```

Use short public labels for suite, case, revision, invariant and tool names. Tool labels indicate observations only. For more detail supply SDK Operation records with participant, call_id, name, arguments, status and optional response, error or state_changed. Only claim verified changes. Missing operations disable comparison, while an empty list means no calls were observed. Set require_operations=True to block missing, ambiguous or unresolved observations. Optional signals alone do not fail a gate. Independently grade any required state effects as invariants. The developer owns isolation, retries, deadlines and cleanup. Async callables and causal diagnosis of arbitrary functions are unsupported.

## Review and replace

- Exit 0 means complete with no new regression. Known failures remain visible. Exit 1 means a new loss or invariant violation. Exit 2 indicates configuration or reference errors. Exit 3 indicates incomplete required evidence or operational failure and takes precedence over 1.
- Only baseline can publish. Use `--allow-failures` alongside `--approve` only for reviewed, scored failures. Missing verdicts always block approval. Change evaluator_revision when grading changes.
- To replace, review the new reference and append `--replace FULL_CURRENT_DIGEST` to the approval command. Older snapshots remain. Pin a trusted digest with `test --expected-digest FULL_DIGEST` in automation.
- Keep .driftguard private. The suite directory holds current.json, digest-named snapshots and comparison.key. Back up the key separately from shared reports. Protect the directory against writers and mount it read-only for candidate jobs. A stale .writer directory after a killed writer requires checking that no writer is active before manual removal.
- Suites execute trusted Python in-process. Neither the CLI nor fingerprints sandbox malicious code. Reports suppress payloads and exception text. Public labels, independent logging, subprocesses and external side effects remain your responsibility.

See [research integrations](integrations.md) for restorable environments and [Sierra imports](tau.md) for pre-existing result files.

## Record, compare and inspect

In a fresh directory with the installed CLI, run the following commands. If you already approved the cart reference, use a new demo directory. Recording runs the selected agent once per case. Each trace path must be new.

```sh
driftguard init
driftguard baseline --agent reference --revision v1 --approve --record-dir before
driftguard test --agent candidate --revision v2 --record-dir after
driftguard diff before/cart/two/0.json after/cart/two/0.json
driftguard replay after/cart/two/0.json --mode playback
```

The test and diff intentionally return 1. The second cart.add is missing. Repeated calls make individual identity ambiguous. This difference helps investigation without proving cause. Playback displays the recorded failure and returns 0 for successful inspection. It reads the specified JSON file without importing suite.py, contacting providers, running tools or restoring state. Append `--format json` for structured output. The existing research diagnosis and replay functions have separate restoration and intervention requirements.

From Python, pass `record_dir=Path("before")` to baseline or `record_dir=Path("after")` to test. The SDK captures returned operations, case and revision metadata, termination, verdict and invariants. Use `observe` inside your synchronous function for details only your agent knows.

```python
from driftguard_evals.sdk import observe


def lookup(data):
    observe("request", name="lookup", call_id="q1", value=data)
    observe("dispatch", call_id="q1")
    result = {"found": data["sku"] in {"A", "B"}}
    observe("success", call_id="q1", value=result)
    return result
```

Use `observe("rejected", call_id="q1")` before dispatch if the request was blocked. Use `observe("memory", value=ordered_ids)`, `observe("model_response", value=reply)` or `observe("state", name="final", value=state)` for other channels. A missing response stays unresolved. Pass a Result with rich Operation records for required SDK operations. Bare labels show observations only. Avoid reporting the same operation twice. See [trace contract and verification](portable_traces.md).

Keep trace directories private. Payloads and call IDs become keyed digests. Use only safe public labels. A different comparison key prevents verifying task identity and produces exit 3. A checksum detects corruption but cannot authenticate a file an attacker can replace. Never load untrusted Python suites.
