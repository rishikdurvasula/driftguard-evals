# Terminal demonstration

After [installation](../README.md#install-from-a-local-build), use the active environment and retained checkout path. For a short recording, run `bash "$project/examples/cart_demo.sh"`. The optional preview uses `bash "$project/examples/cart_demo.sh" --preview` with the [telemetry extra](observability.md). Aim for about a minute of narration. No human timing has been measured.

1. Show the generated suite. The evaluator expects two items.
2. Approve the reference, then run it again as a passing control. The changed agent adds just one item.
3. Point out the second operation in the diff. Repeated labels make exact matching ambiguous.
4. Play back the recording. The stored failure remains visible even though inspection succeeds. The optional preview shows two independent projections linked to a comparison.

The [script](../examples/cart_demo.sh) checks both expected failures and prints a private working directory on stderr. Keep it off screen. The following stdout was captured with preview enabled. Fresh approvals generate different digests.

```text
Created cart suite. Run driftguard baseline --agent reference --revision v1 --approve
Approved cart baseline 3dd68a8c74813762b7c245c4c9de80020de7945841864f7ae22cf6387561991a
cart  v1 → v1  baseline 3dd68a8c74813762b7c245c4c9de80020de7945841864f7ae22cf6387561991a
two  PASS → PASS  preserved
Diagnosis unavailable (no replay state)
1 cases · 0 regressions · exit 0
cart  v1 → v2  baseline 3dd68a8c74813762b7c245c4c9de80020de7945841864f7ae22cf6387561991a
two  PASS → FAIL  regression
  assistant first difference at operation 2
    removed cart.add
    Repeated operations make alignment ambiguous
Diagnosis unavailable (no replay state)
1 cases · 1 regressions · exit 1
cart/two  PASS → FAIL  regression=True
First observable difference {'reference': 2, 'candidate': None, 'reference_kind': 'operation', 'candidate_kind': None}
assistant removed cart.add
Repeated operations make alignment ambiguous
changes ['outcome', 'tools']
unavailable ['model', 'memory', 'state', 'operational']
Causality unestablished
exit 1
Historical playback · cart/two · recorded FAIL · returned
1 assistant operation cart.add
model unavailable
memory unavailable
state unavailable
operational unavailable
exit 0
Export preview · persistence unconfirmed
Recorded reference · pass · 2 events · 0 omitted
  1 operation cart.add
  2 operation cart.add
Recorded candidate · fail · 1 events · 0 omitted
  1 operation cart.add
Comparison · regression True · gate 1 · 2 links

```

## Controlled research walkthrough

The default walkthrough uses deterministic engineering fixtures. It starts from a successful inventory baseline, observes an incorrect stock allocation under drift, diagnoses the supplied stale episode, validates a repair on additional tasks, replays with the accepted overlay, and rolls back.

### CLI

From the checkout:

```bash
uv sync --locked
uv run --locked python examples/release_demo.py --root artifacts
uv run --locked driftguard report scripted-demo --root artifacts --format json
```

The JSON walkthrough shows `baseline_success`, `drifted_success`, ranked diagnosis evidence, the held-out repair result, and `rollback_restored_context`. Inspect `artifacts/scripted-demo/archive` for paired reports and traces, and the run directory for the walkthrough journal and JSON result. Rerunning the command resumes the experiment and creates a fresh demonstration journal.

### Notebook

Open [release_demo.ipynb](../examples/release_demo.ipynb) from the checkout with the project Python kernel. The cells call the same walkthrough helper as the CLI. They print the regression and diagnosis, held-out decision, overlay result, and summary. The offline test suite executes these code cells without a Jupyter dependency.

### Live equivalent

After separate approval and dependency setup, use the live CLI and notebook commands in the [verification runbook](verification_runbook.md). The same workflow can return inconclusive when the model shows no reproducible regression or the holdout rejects a repair.
