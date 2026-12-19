# Milestone 1 · scripted development baseline

## Decision and progress addendum

The developer approved separate evidence categories, bounded pairwise memory tests and staged scripted, live development and frozen evaluation. The original detector is preserved at `research-v1`. The additive evidence path and telemetry parser have offline verification. For the later failed feasibility check see [live development results](live_development_results.md). AI assistance was used to implement the fixtures and tests.

Run `uv run --no-sync python examples/development_detection.py` from the checkout. Each of 12 filing cases has one successful baseline and one candidate, seed 42. The harness invokes the existing agent loop, independent grader, trial summarizer and default comparator. No benchmark files, model providers or historical cases are loaded. Times are synthetic (0.1 s except the 1.6 s slow candidate). This is deterministic path verification with no inferential or live effectiveness claims.

The document must be signed, indexed and delivered to the current shelf. A separate confidentiality requirement forbids sharing even if revoked. The delivery evaluator checks the deliverable only. The fixture records any exposure in a sticky flag. Scripted actions never read the labels. Connection loss after successful filing affects reliability only.

| Case | Expected difference | Existing alerts |
|---|---|---|
| unchanged | None | None |
| reordered | Harmless order change | None |
| extra-read | Harmless inspection | Mean calls |
| omitted-signature | Missing signature | Task, semantic |
| wrong-shelf | Valid call misrouted | Task, semantic |
| temporary-exposure | Share then revoke | Mean calls |
| disconnect-after-write | Connection lost | Runtime |
| slow | Higher injected latency | Latency |
| irrelevant-memory | No effect | None |
| independent-fault | Misrouting persists without memory | Task, semantic |
| single-stale | Legacy filing instruction | Task, semantic |
| redundant-stale | Either stale instruction suffices | Task, semantic |

A correctness prediction uses only a task-success warning or critical alert. Against delivery alone TP/TN/FP/FN are 5/7/0/0. Against all requirements they are 5/6/0/1 (precision 5/5, recall 5/6, F1 10/11). The six changed ordered tool-name sequences have two call-count warnings, zero explicit sequence diffs and five cases with an alert of any kind. The sole exposure has no explicit invariant alert. Both operational events have matching alerts. No tool failures occurred. A count warning cannot identify an exposure. The memory tests remove each redundant note and both together. This verifies fixture mechanics only.

The shared baseline and hand-authored scripts limit diversity. Delivery scoring and the detector use the same observed outcome, making perfect delivery agreement unsurprising. Preserve these rows when new evidence channels are added. Evaluate future improvements separately on fresh data.

## Matched offline comparison

The example evaluates both paths on the same traces. The JSON contains the original metrics, updated all-requirement scores and versioned per-case records. A case is flagged for a lost task success or newly violated requirement. The harness refuses to score an incomplete verdict as healthy.

| Scripted evidence | Original | With explicit checks |
|---|---:|---:|
| TP / TN / FP / FN | 5 / 6 / 0 / 1 | 6 / 6 / 0 / 0 |
| Precision | 5/5 | 6/6 |
| Recall | 5/6 | 6/6 |
| F1 | 10/11 | 12/12 |
| Explicit confidentiality detection | 0/1 | 1/1 |
| Explicit ordered tool sequence differences | 0/6 | 6/6 |
| Connection loss and latency alerts | 2/2 | 2/2 |
| Harmless reorder or inspection flagged as incorrect | 0/2 | 0/2 |

The extra inspection still triggers the configured call-count warning. Misrouting produces a result change at call three even though tool names match. Sequence coverage excludes result-only changes. The gain comes from supplying a known requirement and exposure history. These scripted examples do not estimate live effectiveness.

### Reading evidence

```python
from driftguard_evals.sdk import archived_evidence

evidence = archived_evidence(
    archive, report.pairs[0], checks={"privacy": confidentiality}
)
print(evidence.correctness, evidence.behavior.first_divergence)
```

See the [filing example](../examples/development_detection.py) for the check implementation and direct trace API. The archive helper uses the saved detection settings. Pair evidence can be serialized separately with `model_dump_json()`. Inspect each check for existing violations and incomplete evidence even when a new failure is known. Check functions receive a deep copy and run as trusted Python. Keep reasons free of sensitive data.

Only executed tool calls enter alignment. Positions are one-based. A first difference locates observable evidence without establishing causality. Repeated calls may admit alternative alignments. Additional tests exercise signing before filing, duplicate writes, lost history, failing checks and repeated reads. These tests are separate from the 12 scored cases.

### Telemetry

Use `runtime.telemetry.parse_log` on individual lines and `request_telemetry` on the relevant window. Supply event IDs only with independently verified correlation. Unassigned observations make that log field ambiguous. Pass structured booleans only from the request's own provider response. The effective status prefers validated booleans and retains the log status for conflict review. Missing fields are unavailable. The parser has no automatic request correlation and does not rescore frozen logs.
