# Milestone 4 · deterministic inspection and trace comparison

Historical proposal. The developer selected 1A, 2A and 3A. See [implemented behavior](portable_traces.md). This AI-assisted audit uses Milestone 3 commit `4e73294`. The goal is to explain where two agent executions first differ while keeping offline inspection safe. Determinism applies to reading, rendering and comparing fixed evidence. Generating another response from a live model carries no such guarantee.

## What we can reuse

| Code under src/driftguard_evals | Evidence available and boundary |
|---|---|
| runtime/agent.py, runtime/model.py, schemas.py | ExecutionTrace v1 stores task, tool definitions, limits, behavior profile, model settings, ordered prompt, assistant and tool messages, initial and final snapshots, outcome, termination, optional error, memory, trust and model call count. Assistant messages are validated replies. Failed requests can have no assistant reply. No universal provider wire transcript or tool request ID exists. |
| runtime/agent.py and regression/evidence.py | run_agent appends a batch before checking its total budget. tool_call_limit rejects the entire last batch. An execution exception produces a failed ToolMessage and stops the remaining suffix. _executed pairs only ordered returned calls. Preserve all requests before using align_operations. A failed result alone cannot establish pre-dispatch rejection or rollback. |
| memory/records.py, tracing/snapshots.py | MemoryContext preserves supplied episodes in order, policy, rendered text and embedding settings. Distinguish retrieval from supplied context. SnapshotManager verifies content and environment, schema and behavior compatibility before restore. Endpoints alone cannot identify which call changed state. |
| runtime/ollama.py, runtime/telemetry.py | Model settings include provider and configuration. The optional response observer is a capture point. parse_log and request_telemetry preserve positive, negative, ambiguous and unavailable flags. Structured booleans take precedence with log status retained. Require independently correlated request IDs. Never infer identity from time proximity. |
| regression/archive.py, experiments/registry.py | ExperimentArchive indexes TrialArtifact in SQLite and checks file hashes when integrity.json exists. WorkflowRegistry checks payload envelopes. A missing historical seal means integrity unknown. Inspection should parse bounded local bytes without opening a writable registry or invoking recovery. |
| diagnosis/replay.py, diagnosis/engine.py | EnvironmentReplay recovers the prompt, restores a fresh adapter, verifies tools and model settings, then calls run_agent with fixed context. The fingerprint binds replay version, adapter/evaluator revision, corpus, initial state and versions, profile, prompt, task, tools, limits, ordered context, model settings, deterministic identity and seed. An in-memory replay cache requires a deterministic key and eligible termination. apply_intervention preserves unaffected ordering. Keep existing research eligibility and budget checks. |
| observations.py, integrations/tau.py | Operation and the importer retain participant, call ID, arguments, response status and optional state evidence. Ambiguous IDs and orphan responses survive. Imported records lack general restore capability. The normalized list cannot recover original response chronology. |
| callable_suite.py, references.py | Capture around _grade before converting to Grade. Case inputs are copied. Independent verdicts, invariant checks and exceptions are available. Result.operations may be absent, empty, labels or rich operations. Label-only evidence cannot prove dispatch. Existing keyed baseline summaries omit payloads and full ordering across event types. Keep references unchanged. |

## Three decisions for approval

| Choice | A | B |
|---|---|---|
| 1. Portable storage | One bounded JSON document per case, published atomically. Simple validation and exchange. A crash before publication loses the partial trace. | JSON manifest plus JSONL events. Incremental recording and partial recovery, with additional sealing, truncation and file association rules. |
| 2. Recording boundary | Optional recorder on SDK baseline/test and CLI --record-dir. Reuses case selection, grading and existing exit codes. Requires a reference for candidate tests. | Standalone record command and SDK function using the same per-case grading function. Supports an exploratory run before approval. Adds a second command path and requires clear unapproved provenance. |
| 3. Public replay scope | Recorded playback and diff only. Lowest side-effect risk. Defer executing recorded responses. | Also support controlled re-execution for verified, private internal fixtures with isolated built-in tools. Tests restoration and tool drift. Requires transcript guards and a narrower supported input set. |

The examples below illustrate the A paths and the optional 3B extension. Standalone JSONL is also possible, but an event stream alone cannot prove that its end was recorded. A mandatory header, trailer and integrity check would be needed. No selection has been made.

## Portable record v1

Use a small typed envelope independent of ExecutionTrace.trace_version and the callable report schema. One logical record per case and trial. Illustrative abridged content follows.

```json
{
  "schema_version": 1,
  "trace_id": "t1",
  "suite": "cart", "case": "two", "trial": 0,
  "agent_revision": "v1", "evaluator_revision": "cart-v1",
  "source": {"kind": "callable", "mode": "original"},
  "coverage": {"tools": "observed", "memory": "unavailable", "model": "unavailable", "state": "unavailable"},
  "events": [
    {"seq": 1, "actor": "assistant", "kind": "operation_observed", "name": "cart.add"},
    {"seq": 2, "actor": "assistant", "kind": "operation_observed", "name": "cart.add"}
  ],
  "termination": "returned",
  "evaluation": {"passed": true, "invariants": {}}
}
```

- Bind task fingerprint, evidence requirements, provider/model identity, configuration fingerprint, seed and policy where recorded. Include producer version, original source digest, integrity status, key ID, completeness, parent digest, mode, cache status and intervention identity where relevant. Unknown values remain null. Keep sensitive payloads outside the default artifact.
- Use contiguous sequence numbers, stable actor labels, typed kinds and local request references. Support model request/reply, tool request, dispatch, explicit rejection, return/error, memory retrieval/supply, state checkpoint and operational observation. Store a correlation reference and optional parent for later span mapping. A compact summary may link a result by ID without claiming a timestamp. Never synthesize cross-actor order from separate summaries.
- Record coverage per channel as observed, partial or unavailable. Observed with zero events means known empty. Record redaction and incomparable keys independently. Retain optional timing as diagnostics. Avoid exporting private native IDs directly.
- Project ExecutionTrace v1 and TrialArtifact in memory. Derive unique internal references from turn plus batch slot, marked as derived. Preserve verified historic budget rejection and skipped suffixes only under known runtime semantics. Missing legacy memory and model_calls stay unknown. Preserve unsupported or orphan evidence explicitly. No historical rewrite, new mandatory trace fields or migration of approved baseline snapshots.

## Recording interface

For 2A, allow `test(suite, candidate, revision="v2", record_dir=path)` and the same option on baseline. For 2B, use `record(suite, candidate, revision="v2", output=path)` with no authority to publish a reference. Reuse the per-case boundary, case copy, Operation and Verdict. Never rerun a case to obtain its trace.

For detailed events, a developer can pass a local recorder into their own loop through a closure. Illustrative calls are `rec.tool_request(id, name, args)`, `rec.dispatched(id)`, `rec.tool_result(id, result)` or `rec.rejected(id, code)`, with analogous model, memory and state observations. The developer calls the tool. The recorder only observes. Match by actor and local ID. Preserve duplicate, late or conflicting observations as ambiguous. Avoid double-counting a detailed stream and a returned summary. Prefer detailed evidence for the same request and flag conflicts.

Automatic capture covers the suite boundary, returned observations, evaluation and termination. Internal traces already provide their recorded transcript. External model traffic, unreported tools, memory ordering, pre-dispatch rejection and intermediate state require instrumentation. No global patching, tool wrappers that retry calls, callback serialization or implicit network activity. Isolate case buffers. Mark failed capture incomplete and return 3 for requested recording failures while retaining the actual verdict. Keep baseline approval separate from trace publication and report each publication status.

## Replay capabilities and safety

| Mode | Current support | Prerequisites, effect and provenance |
|---|---|---|
| Recorded playback | Data readable today, no public player | Validate and render recorded evidence only. No suite loading, plugins, factories, providers, tools, evaluators, state restoration, cache writes or network. Record source digest and mode in output. No new verdict. |
| Controlled re-execution | ScriptedModel can consume assistant turns. No general transcript verifier. | Under 3B require a trusted private complete transcript, independently pinned digest, verified initial snapshot, matching task, tools, limits, adapter, evaluator and ordered context. Explicitly selected isolated local built-in fixture only. No external writes or model calls. Reject unsupported or partial traces before dispatch. |
| Fresh replay | Existing research model factory path | Requires restored state, pinned provider/model identity, configuration, seed policy, prompt and context plus separate inference authorization. New model and tool activity. Bypass deterministic cache for an actual fresh sample. Record new attempt ID, parent and actual settings. Outside public scope. |
| Counterfactual replay | Existing research interventions including pairwise memory removal | Requires eligible restored execution, matched control, declared intervention and budget. May invoke a model and isolated tools. Record intervention, control fingerprint, seed, cache provenance and new outcomes. No causal conclusion from a passive diff. Outside public scope. |

For 3B, a guarded scripted responder must check the actual prompt, tool contracts and transcript prefix before each reply. Stop at changed feedback, exhausted replies or unused turns. Compare final state and outcome even after the last reply. Never fall back to generation. ScriptedModel reports a scripted provider, so EnvironmentReplay's settings check prevents treating it as the original live provider. Separate original and actual identities, preserve existing checks and use distinct mode plus transcript digest for any future cache key. Start uncached. Public trace content cannot choose a factory, endpoint, tool implementation or filesystem path.

## Diff and commands

Validate identity and coverage first. Different agent revisions are expected. A task, evaluator or policy mismatch prevents a matched verdict. Align **all requests** by actor with align_operations using comparable name and argument tokens. Join responses separately by local identity. Mark indistinguishable repetitions ambiguous. Diff status and returned content independently. Never substitute a common fake argument for unavailable content. Use label-only alignment with explicit coverage limits when necessary.

Compare recorded model replies by matched turn, memory membership with multiplicity then sequence, comparable state checkpoints, termination, invariant transitions, outcome and operational evidence. Ignore fresh IDs, absolute time and cache timing for semantic equality. Report first observable divergence by recorded order with both positions. If order is partial, report per-channel first differences. Fixed sort and tie rules make output stable. Only matched task loss or a new required invariant violation triggers a correctness regression.

```sh
driftguard baseline --agent reference --revision v1 --approve --record-dir before
driftguard test --agent candidate --revision v2 --record-dir after
driftguard diff before/cart/two/0.json after/cart/two/0.json
driftguard replay after/cart/two/0.json --mode playback
```

For 2B the recording commands become `driftguard record --agent reference --revision v1 --output before` and the analogous candidate command. Refuse overwrites. Require explicit --mode. Only expose controlled if 3B ships. Never load a suite for diff or playback. Use --format json with a versioned object on stdout. Escape terminal controls, omit private content and keep diagnostics separate.

```text
cart/two  PASS → FAIL    first assistant difference 2
removed cart.add    repeated identity ambiguous
state unavailable    cause unestablished    exit 1
```

```json
{"schema_version":1,"case":"two","outcome":"regression","first":{"actor":"assistant","step":2,"kind":"removed","name":"cart.add","ambiguous":true},"state":"unavailable","exit_code":1}
```

Exit 0 means successful inspection or complete matched comparison without a new loss. Playback of a recorded failure still identifies that failure. Exit 1 means matched regression. Exit 2 covers malformed, corrupted or incompatible input, unsupported version or unsupported mode. Exit 3 covers incomplete required evidence, operational errors or unavailable execution prerequisites. Preserve known losses under mixed exit 3. Example errors include “Unsupported trace version. Use a compatible reader”, “Digest mismatch. Obtain a trusted copy” and “Controlled replay requires a verified isolated snapshot. Use playback”.

## Privacy, integrity and release constraints

Default to public labels, bounded status codes and keyed comparisons only. No plaintext prompts, completions, arguments, tool results, state, URLs, credentials, stack traces or raw logs. Keep private content opt-in per channel, credential-filtered before storage and owner-readable only. Never assume filtering arbitrary text is perfect. Store raw data separately, excluded from builds and Git. Share reviewed summary reports only.

Use canonical, domain-separated HMAC-SHA256 with a dedicated comparison key provisioned separately from artifacts. Never export the baseline comparison.key. Include a nonsecret key ID and normalization version. Compare tokens only within the same verified key domain. Different machines can share a scoped secret through trusted CI provisioning. For forks or unrelated keys, compare public evidence only and mark protected fields incomparable. Required gaps block a green gate. Use a separate trusted digest pin or integrity key. A self-contained checksum detects accidental damage only.

Proposed limits per case are 8 MiB total, 10,000 events, 64 KiB per field and 32 nesting levels. Bound bytes before parsing and enforce depth safely. Reject duplicate keys, nonfinite values, invalid sequence links, unsupported kinds, oversized files and trailing data. Reject symlinks and path traversal. No pickle, imports, shell evaluation, external references or automatic remediation. Atomic local writes only for explicit recording. Require separate trust and isolation checks before any execution.

Release backlog remains open. Keep build caches outside excluded directories and retain installed-archive checks. Human quickstart timing, remote CI execution, distribution eligibility and external CLI conflicts do not block local implementation. Consumer CI needs trusted digest and key provisioning before cross-job comparisons. Stale writer recovery remains manual after verifying writer inactivity. Avoid sharing or extending baseline locks for trace writes. Establish the trace key contract and private-file exclusions before recording real data. None of these items requires a broader release project now.

## Prioritized acceptance plan

1. **Contract and loading.** Round-trip v1, project original and legacy traces without edits, distinguish absent from empty, reject malformed, oversized, tampered and future versions. Verify no registry writes.
2. **Recording.** Run the installed cart suite exactly once per case with and without capture. Verify identical functional behavior and call counts. Include explicit rejection, unresolved, skipped, duplicate and orphan evidence. Test failed capture, independent cases, sentinel secrets and incompatible keys.
3. **Comparison.** Require byte-stable A/A reports with no invented divergence. Test additions, removals, reorders, edits to arguments and results, ambiguity, changed model replies, memory order versus membership, missing state, termination, invariants, operational errors and behavior-only changes. Exercise all exit codes including mixed failures.
4. **Playback.** Block sockets, subprocesses, suite imports, model calls and tool dispatch with failing spies. Include hostile recorded text. Verify provenance and no mutations. Under 3B additionally test refused restore, mismatched contracts, changed prefix, missing replies, isolated successful replay and no fallback.
5. **Installed demonstration.** Install wheel and source archive separately outside the checkout. Use the existing SDK cart example. Verify the second cart.add disappears, the candidate exits 1, repeated identity remains ambiguous, playback exits 0 and JSON agrees with terminal output. Run Ruff, the full offline suite and archived research compatibility tests. No live services or datasets.

## Interview questions

- **Why preserve unmatched requests?** A blocked batch can contain several requests and zero results. Looking only at results hides the decision that triggered rejection.
- **Why guard recorded model responses?** Changed tool feedback invalidates the context for the next recorded response. Continuing could misrepresent an impossible trajectory.
- **Why can two fingerprints be incomparable?** Different keys yield different tokens for identical values. Reporting unknown prevents false drift and avoids exposing raw values.
