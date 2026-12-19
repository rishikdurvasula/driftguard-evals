# DriftGuard — Architectural Decision Log

## ADR-001: Shared Data Contracts

**Phase:** 1 — Environment Simulator  
**Task:** 1 — Shared Data Models  
**Status:** Implementation provided; local testing pending.

### Objective

Establish standardized data contracts between the agent runtime, environment simulator, evaluation system, and counterfactual replay engine.

### Architectural Decisions

| Decision | Rationale | Tradeoff |
|---|---|---|
| Hybrid data representation | Generic runtime interfaces with tool-specific validation allow new environments without modifying the core runtime. | Requires an additional validation layer. |
| Frozen Pydantic models | Prevent accidental field reassignment in historical execution records. | Nested dictionaries remain mutable. |
| Selectively strict validation | Enforce correctness on critical fields while maintaining flexible tool payloads. | Requires explicit validation rules at execution boundaries. |
| Structured errors with metadata | Enable programmatic failure categorization, diagnosis, and recovery. | More complexity than simple error strings. |
| JSON-compatible payloads | Support serialization, persistent storage, and execution replay. | Restricts arbitrary Python objects. |
| Cross-field validation | Enforce consistency between execution status and error information. | Introduces additional validation logic. |
| Separate tool results and task outcomes | Distinguish successful API execution from successful task completion. | Requires independent outcome verification. |
| Reject unknown fields | Detect malformed records rather than silently discarding information. | Reduces tolerance for unexpected schema changes. |

### Engineering Principles

- Separation of concerns
- Extensibility without modifying core infrastructure
- Data integrity and reproducibility
- Explicit validation boundaries
- Machine-readable error handling
- Balance between correctness, simplicity, and maintainability

### Known Limitations

- Frozen Pydantic models provide shallow rather than deep immutability.
- Tool-specific argument validation has not yet been implemented.
- Snapshot isolation must be enforced before counterfactual replay.
- Local test results remain unverified.

### Interview Talking Point

I designed hybrid data contracts that decouple the agent runtime from environment-specific implementations. I used frozen Pydantic models, selectively strict validation, and structured error metadata to establish reliable execution records that can support future regression detection and counterfactual replay. I also separated tool execution success from task-level success because an agent can execute a valid API call while producing an incorrect real-world outcome.



## ADR-002: Environment Abstraction and State Management

**Phase:** 1 — Environment Simulator  
**Task:** 2 — Environment Interface  
**Status:** Implementation provided; local testing pending.

### Objective

Create a reusable environment abstraction that decouples agent execution from environment-specific business logic while supporting isolated state restoration and independent task evaluation.

### Architectural Decisions

| Decision | Rationale | Tradeoff |
|---|---|---|
| Abstract base class | Enforce required methods and reuse shared environment infrastructure. | Concrete environments depend on a common parent class. |
| Stateful environments | Encapsulate live state and simulate realistic API interactions. | State mutations must be carefully controlled. |
| Dictionary-based dispatch | Decouple tool selection from tool implementation through average O(1) lookup. | Handler mappings must be maintained and currently rebuilt per call. |
| Deep-copied snapshots | Isolate historical state from live environment mutations. | O(s) time and space overhead relative to state size. |
| Independent evaluator | Separate action execution from task-level correctness verification. | Requires separate environment-specific grading implementations. |
| JSON Schema tool definitions | Advertise available tools and argument structures to future LLM integrations. | Tool definitions and handlers must remain consistent. |
| Defensive copying | Reduce accidental mutation across execution and state boundaries. | Additional copying overhead. |

### Engineering Principles

- Abstraction and polymorphism
- Dependency inversion
- Encapsulation
- Separation of concerns
- Defensive copying
- State isolation
- Independent verification
- Deterministic replay of deterministic environment transitions

### Known Limitations

- Snapshots are isolated but not deeply immutable.
- Snapshot restoration currently assumes trusted input.
- No concurrency protection or environment versioning.
- Full-state copying may become expensive for large environments.
- Deterministic LLM replay has not yet been implemented.

### Interview Talking Point

I designed an abstract environment interface that decouples the agent runtime from environment-specific business logic. I used dictionary-based tool dispatch to avoid environment-specific conditional chains and stateful environments with defensive snapshot copying to support reproducible experiments. I separated evaluation from execution so that task correctness can be independently verified. I intentionally prioritized simplicity over advanced state-management techniques while preserving a path toward more scalable snapshot mechanisms.






## ADR-003: Deterministic Payment Simulation Environment

**Phase:** 1 — Environment Simulator  
**Task:** 3 — Payment Simulation  
**Status:** Implementation provided; local verification pending.

### Objective

Build a deterministic payment environment that serves as a controlled benchmark for future AI agent regression detection, counterfactual replay, and automated repair.

### Architectural Decisions

| Decision | Rationale | Tradeoff |
|---|---|---|
| Integer cents | Exact monetary arithmetic and reliable comparisons. | Requires explicit unit conversion and fixed monetary precision. |
| Mutable balances and transaction dictionary | Efficient balance and transaction lookup. | Multiple state components must remain consistent. |
| Validate before mutation | Reject expected failures without copying the entire state. | Does not guarantee rollback for unexpected exceptions. |
| Optional idempotency keys | Support safe retries while allowing legitimate repeated payments. | Callers must correctly supply and reuse keys. |
| Dedicated Pydantic argument models | Strong tool-specific validation while maintaining a generic runtime. | Additional models and validation overhead. |
| Automatic JSON Schema generation | Maintain consistency between advertised tool schemas and argument validation. | Business rules still require separate enforcement. |
| Sequential transaction identifiers | Reproduce transaction identifiers when restoring snapshots. | Identifiers are not globally unique across environments. |
| Combined independent evaluation | Verify balances, transaction history, duplicate payments, and financial invariants. | Requires richer expected-state definitions. |
| Counter-based transaction comparison | Detect duplicate and unintended transactions without relying on transaction order. | Cannot verify order-sensitive behavior. |
| Unified mutable state | Include balances, transactions, idempotency records, and counters in snapshots. | Full-state copying overhead increases with environment size. |

### Engineering Principles

- Exact numerical representation
- Separation of concerns
- Hybrid schema validation
- Financial state invariants
- Idempotent API design
- Deterministic execution
- State isolation
- Independent semantic evaluation
- Explicit error handling

### Complexity

- Balance lookup: O(1) average.
- Transaction lookup: O(1) average.
- Payment mutation: O(1) average for bounded-size records.
- Idempotency lookup: O(1) average.
- Snapshot and restoration: O(s).
- Combined evaluation: O(a + t + k) average.

### Known Limitations

- Single-threaded, in-memory simulation.
- No database durability or full ACID guarantees.
- Unexpected exceptions during mutation may cause partial state changes.
- Optional idempotency does not prevent every duplicate payment.
- Snapshot restoration assumes trusted input.
- Evaluation checks final state rather than every intermediate transition.
- Transaction comparison does not verify ordering.
- No LLM integration or environmental drift yet.

### Interview Talking Point

I implemented a deterministic payment simulation environment as a controlled benchmark for AI agent reliability. I represented money using integer cents to eliminate floating-point precision issues, used dictionary-based transaction storage for efficient lookup, and introduced optional idempotency keys to support safe retries. I selected validate-then-mutate semantics to avoid full-state copying on every payment while acknowledging the absence of complete transactional guarantees. All mutable execution state, including transaction counters and idempotency records, is captured in snapshots to support reproducible replay. An independent evaluator verifies both final balances and transaction history, allowing the system to distinguish successful tool execution from actual task correctness.


## ADR-004: Snapshot Integrity and Deterministic Environment Replay

**Phase:** 1 — Environment Simulator  
**Task:** 4 — Snapshot and Restoration Verification  
**Status:** Implementation provided; local verification pending.

### Objective

Establish reliable snapshot capture, integrity verification, compatibility checking, and restoration mechanisms to support controlled counterfactual experiments.

### Architectural Decisions

| Decision | Rationale | Tradeoff |
|---|---|---|
| Typed Pydantic snapshot wrapper | Standardize state and metadata while preserving existing data contracts. | Nested dictionaries remain mutable. |
| SHA-256 fingerprinting | Generate compact, deterministic state identifiers and detect accidental corruption. | Requires serialization and hashing overhead. |
| Deterministic JSON serialization | Ensure equivalent dictionaries produce identical fingerprints regardless of insertion order. | Sorting keys introduces additional computational overhead. |
| Environment type and schema version | Prevent common incompatible restoration attempts. | Does not validate environment-specific state structure. |
| Random UUID snapshot identity | Distinguish individual capture events independently of state contents. | Snapshot identifiers are not deterministic. |
| Caller-owned snapshots | Avoid unnecessary storage infrastructure and make ownership explicit. | No automatic indexing or persistence. |
| Reuse environment instances | Minimize initialization overhead and preserve existing environment abstractions. | Requires complete capture of mutable execution state. |
| Stateless snapshot manager | Separate snapshot orchestration from environment business logic. | Callers manage snapshot lifecycles. |
| Defensive copying | Prevent accidental shared mutable state during restoration. | Additional memory and copying overhead. |
| Unit and seeded randomized testing | Verify explicit edge cases and broader reproducible operation sequences. | Finite seeds cannot establish exhaustive correctness. |

### Engineering Principles

- Deterministic execution
- State isolation
- Reproducibility
- Data integrity verification
- Schema compatibility
- Separation of concerns
- Explicit error handling
- Defensive copying
- Invariant-based testing

### Implementation

Introduced EnvironmentSnapshot with UUID, environment type, schema version, state, and fingerprint.

Implemented SnapshotManager with capture, verify, compatibility validation, and restoration operations.

Preserved existing BaseEnvironment snapshot and restoration functionality.

Added deterministic JSON serialization and SHA-256 hashing.

Added dedicated snapshot compatibility and integrity exceptions.

### Testing Strategy

Standard unit tests verify serialization, fingerprint consistency, snapshot isolation, metadata compatibility, restoration, transaction counters, and idempotency records.

Seeded randomized tests generate reproducible payment sequences and verify deterministic replay, financial invariants, failed-operation state preservation, and midpoint restoration.

The planned randomized test workload contains 1,950 tool executions. Actual test results remain subject to local verification.

### Known Limitations

- Snapshot dictionaries are not deeply immutable.
- Fingerprints provide integrity checking but not cryptographic authentication.
- Compatibility validation checks metadata rather than full state semantics.
- Snapshot restoration does not modify the environment's constructor-defined reset state.
- Shared environment instances require complete mutable-state capture.
- No concurrent experiment execution, persistence, schema migration, or behavior versioning.
- Deterministic environment replay does not guarantee deterministic LLM inference.

### Interview Talking Point

I designed a snapshot management layer to support reproducible counterfactual experiments for AI agents. Rather than replacing the existing environment abstraction, I introduced typed snapshot records containing compatibility metadata, UUIDs, and SHA-256 state fingerprints. Deterministic JSON serialization ensures equivalent states produce consistent fingerprints, while UUIDs distinguish individual capture events. Before restoring a snapshot, the manager validates environment compatibility and state integrity. I used seeded randomized testing alongside standard unit tests to verify deterministic execution, state isolation, and financial invariants across reproducible operation sequences.

## ADR-005 — Versioned payment behavior and executable drift benchmarks

**Phase 1, Tasks 5 and 6** · Implemented and verified

### Decisions and tradeoffs

| Approved decision | Rationale and tradeoff |
|---|---|
| Typed, composable configuration | A frozen payment profile defines the amount unit, recipient argument name, and optional cents-denominated cap. These settings share one ledger and execution path. Additional kinds of drift require extending the profile and payment boundary. |
| Behavior revision independent of state schema | A profile has a name and positive integer revision. Its compatibility identifier includes a digest of the full normalized configuration, so two profiles with the same name and revision but different settings cannot share snapshots. Advance the revision when execution semantics change without a settings change. |
| In-place behavior transitions | Switching takes effect for tool discovery and calls immediately and preserves balances, transactions, idempotency records, and the next transaction ID. Reset returns the ledger to its constructor state and retains the active behavior. Switch explicitly to restore a previous behavior. |
| Exact snapshot compatibility | Managed restore requires matching environment type, state schema, and active behavior. Legacy snapshot JSON without a behavior version is interpreted as baseline revision 1. The state hash remains state-only, so a behavior switch can leave it identical. |
| JSON manifests and two levels of verification | Checked-in manifests make input calls, stale error expectations, and independently authored expected ledgers reusable. Paired runs isolate controlled regressions. Seeded sequences exercise histories, retries, and failures over five profiles. The corpus has five curated scenarios. |

### Execution semantics

`PaymentEnvironment` defaults to the reserved baseline revision. Use `switch_behavior(profile)` to activate a validated profile. `create_payment` validates the active schema first, accepts positive integers, and multiplies dollar amounts by 100. Ledger records, balances, payment results, and read tools express amounts in cents. The tool definition advertises the active argument name, amount unit, and any cap. A whole-dollar profile must allow at least one dollar when a cap is configured.

After schema validation and unit conversion, an existing idempotency key is matched against the normalized sender, recipient, and cent amount. A match returns the original transaction before applying the new business rule. A mismatch returns `IDEMPOTENCY_CONFLICT`. New requests validate accounts and the cap before checking available funds and writing ledger state. Failed requests leave the key available.

`load_payment_benchmark(path)` validates a JSON file in `benchmarks/`. Its stale run reuses the baseline call sequence after switching behavior. Its corrected run starts from the isolated pre-call snapshot under the active profile. Each expected ledger lists final balances and exact transaction multiplicity. For installment cases, the scenario instruction permits splitting, and the corrected ledger specifies that split explicitly.

### Verification

- All 168 pytest cases passed, including the original 127 cases, five paired benchmarks, and 15 seeded replay cases. Each seeded case ran 98 calls twice for 2,940 drifted tool executions across the replay tests.
- The five baseline runs and five corrected runs met their task expectations. The five stale runs failed their baseline task evaluation and matched the fixture's expected stale behavior. In the semantic case, the stale call succeeded while moving 250,000 cents toward a 2,500-cent goal. Schema failures and cap failures preserved the ledger.
- `uv run ruff format .`, `uv run ruff check .`, and `uv run pytest -v` completed successfully. This verifies the implementations described in ADR-001 through ADR-004 in the current checkout.

### Limitations

The simulator is single-threaded and in memory. Dollar inputs are whole dollars. Managed snapshots require the caller to reconstruct and select the matching profile. Their behavioral metadata is compatibility information, and the integrity hash still covers ledger state only. Raw state restore remains a trusted-input primitive. The benchmark verifies deterministic simulator behavior using scripted calls and is too small to estimate agent performance.


## ADR-006 — Bounded agent runtime and replay traces

**Phase 2** · Runtime implemented and verified offline. Live model acceptance is pending local storage.

### Decisions and tradeoffs

| Approved decision | Implementation and tradeoff |
|---|---|
| Frozen Qwen3 4B through Ollama | The adapter defaults to `qwen3:4b`, temperature 0, seed 42, a 4,096-token context, and up to 512 generated tokens per turn. Thinking is disabled. These settings support repeatable experiments, and actual inference can still vary by model artifact and backend. |
| Direct HTTP | A synchronous, non-streaming `/api/chat` adapter uses standard-library HTTP with an explicit socket timeout and validates the response before returning calls. The same small model interface accepts deterministic scripted responses. |
| Ordered batches | The runtime prechecks the full batch against the remaining tool budget, then executes calls sequentially. The model receives all results on the next turn. Calls within the same batch are selected before any of those results are available. |
| Trace boundaries | Versioned JSON traces retain the task, discovered tools, settings, behavior profile, ordered messages and results, initial and final snapshots, termination reason, and independent outcome. Reconstruct intermediate ledger states by restoring the initial snapshot under the captured profile and re-executing the recorded calls. |

### Execution and evaluation

The agent exposes only the task instruction, active tool definitions, and prior live messages to the model. The payment benchmark runner starts with a fresh ledger and uses the manifest's baseline or corrected expected state for grading. Reference calls and expected state stay outside the model interface. The evaluator grades the final snapshot separately from runtime termination, so a run can end on a provider failure after completing the task.

A nonempty assistant reply with no calls ends the loop. Turn exhaustion and an over-budget batch have separate termination reasons. Tool-declared failures are fed back like other results. An unexpected tool exception records an error and stops the batch. Network failures, HTTP request failures, and malformed or truncated model replies also end the run with a partial trace. The runtime uses no automatic retries.

### Verification and limitations

- Ruff formatting and lint passed. Pytest reported 196 passed and 1 skipped, including all 168 Phase 1 tests.
- Scripted tests exercised all five manifests under baseline and drift, verified ordered feedback, and reconstructed final ledgers from serialized traces. Mocked HTTP verified the Ollama wire format and a complete drifted payment round trip.
- The opt-in live test was skipped due to the storage constraint. The HTTP adapter and real model response quality still require live acceptance.
- The runtime is synchronous, accumulates full conversation history, and records model configuration without pinning model artifacts. Replay assumes the same behavior and deterministic tools. An external tool that mutates state before raising may leave partial effects. Benchmark grading uses the exact reference transaction history, so it can reject a different installment split that reaches the same balances.

### Live acceptance on macOS

Once sufficient storage is available, install Ollama with the official installer:

```bash
curl -fsSL https://ollama.com/install.sh -o /tmp/driftguard-ollama-install.sh &&
  sh /tmp/driftguard-ollama-install.sh
```

If the local server is down, start `ollama serve` in a separate terminal. Then run these commands from the repository:

```bash
curl -fsS http://127.0.0.1:11434/api/version &&
  ollama pull qwen3:4b &&
  DRIFTGUARD_LIVE_OLLAMA=1 uv run pytest -v tests/integration/test_ollama_smoke.py
```

The test requires a successful payment call, a terminal model reply after the tool result, and a passing independent evaluation.


## ADR-007 — Persistent episodic memory and isolated retrieval

**Phase 3** · Implemented and verified offline. Live verification is deferred until the full project is implemented.

### Decisions and tradeoffs

| Approved decision | Implementation and tradeoff |
|---|---|
| Episodic memory | An episode has a UUID, text, and structured provenance. An experience episode groups successful observations from one completed run. This retains related interactions together and makes the episode the unit of removal or replacement. |
| Clone a SQLite corpus per experiment | SQLite backup copies a consistent seed database into a new path and refuses to overwrite an existing destination. Use a separate clone for each paired arm. Replacements preserve the episode ID and recency position. Deletion also removes its cached vectors. |
| Lazy embedding cache and exact ranking | The similarity policy embeds the task instruction and generates missing episode embeddings on demand. It normalizes vectors and ranks by dot product, with newest insertion first on ties. Cache entries are partitioned by canonical embedding settings and invalidated on text replacement. Memoryless and recency policies can run without an embedder. |
| Curated records and explicitly promoted experience | `capture_experience(trace)` returns a candidate from successful observed tool interactions in a completed run. It uses the initial snapshot ID to derive a stable episode ID. Capture reads neither evaluator data nor assistant conclusions and never writes to a corpus. Promote explicitly with `store.add(candidate)` in a designated corpus after paired measurements, or in an isolated clone intended for subsequent runs. Duplicate IDs are rejected. |

### Runtime and experimental boundaries

The runtime retrieves once using the task instruction and appends a structured block containing episode text to the system message. The trace stores the ordered episode records, rendered context, retrieval policy, and similarity settings. Prior traces deserialize without memory data. The benchmark runner continues to pass expected states only to the evaluator and never exposes reference calls or stale-memory labels to the retriever or model. Curate corpus inputs from permitted sources and exclude evaluation-task experience from a corpus used to measure that task.

The local adapter implements Ollama's `/api/embed` endpoint with configurable model, timeout, and dimensions. Retrieval reports provider or vector errors before inference. It uses a linear scan and embeds the query anew each run. Cached vectors are keyed by settings, so changing a model artifact behind an unchanged tag requires selecting a new versioned model identifier or a fresh cache. Promoted episodes can contain task-specific observations or incorrect historical actions. The system prompt identifies their contents as historical reference data.

### Verification

- Ruff formatting and lint checks passed. Pytest reported 211 passed and 2 skipped, including all previously passing Phase 1 and 2 tests.
- Offline tests covered SQLite reopening and clone isolation, ordered policies, persistent lazy caches, content and settings invalidation, deterministic experience capture, trace serialization, and prompt isolation from grading data.
- Mocked HTTP exercised the embedding API contract. The live chat and embedding tests were skipped. The progress tracker records all deferred live verification.


## ADR-008 — Matched regression experiments and indexed reports

**Phase 4** · Implemented and verified offline. Live experiments are deferred until the full project is implemented.

### Decisions and tradeoffs

| Approved decision | Implementation and tradeoff |
|---|---|
| Configurable sequential or concurrent execution | `run_experiment` accepts scenario manifests, a model factory, a seed corpus, settings, and an archive. Workers parallelize pairs. Within each pair, arms run sequentially and alternate which arm goes first across repetitions. Each arm gets a fresh environment and its own SQLite clone of the frozen experiment corpus. The runner checks matched settings, initial-state fingerprints, and supplied memory context. Concurrency can change wall-clock latency. |
| Hybrid detection with explicit severity | Absolute unfavorable deltas receive configurable warning and critical thresholds. Rates use fractions, latency uses seconds, and tool counts use mean calls per trial. Task, aggregate, and experiment severity each retain the highest applicable finding. Statistical evidence appears alongside practical severity. This preserves useful descriptive findings on deterministic or small samples. |
| Paired inference on task success | Only explicitly declared independent units are eligible. Known scripted trials are excluded, and seed differences alone confer no independence. Exact one-sided McNemar compares discordant outcomes. A conservative one-sided Hoeffding bound on paired success loss can support a claim that loss is below the prespecified practical warning margin. A nonsignificant result does not establish this. Alpha is Bonferroni-adjusted for both inferential checks across task and aggregate scopes. |
| JSON artifacts and SQLite index | The archive stores complete trial traces and the frozen seed episodes as JSON, with UUIDs, memory episode links, and a corpus fingerprint. SQLite indexes experiment reports and trial paths and supports search by task, policy, and severity. Staged artifacts are checked against the summaries before publication. A hard process interruption during publication can leave an unindexed JSON directory. |

### Metric and isolation boundaries

Each arm uses the existing evaluator and the manifest's corresponding grading target. Reference calls, expected state, and stale-memory labels stay outside model inputs. Task success comes from the evaluator. Tool failure rate divides failed executed calls by all executed calls and is undefined for an arm with no executed calls. A semantic failure is a normally completed run with at least one executed tool call, zero failed tool calls, and an unsuccessful evaluator outcome. Provider errors and budget exhaustion count in the separate runtime failure rate. Wall-clock timing includes the runtime, retrieval, and evaluation. It excludes corpus cloning and artifact writes.

Supplying distinct model instances and a defensible independent-unit design is the experiment caller's responsibility. The runner verifies matching reported model settings and does not infer independent samples or causal attribution. One report uses one retrieval policy so policy differences can be compared across separate experiments without pooling them.

### Verification

- Ruff formatting and lint checks passed. Pytest reported 226 passed and 2 skipped, including all 211 previously passing tests.
- Scripted cases verified semantic and schema regressions, a corrected control, all three retrieval policies, and sequential versus concurrent repeatability of outcomes and traces apart from identifiers and timing.
- Synthetic cases verified exact paired-test values, insufficient evidence, threshold boundaries, and the distinction between nonsignificance and affirmative evidence below a practical margin. Archive tests verified report and artifact consistency and rejection of conflicting publication.
- Live chat, embedding, and regression experiments remain deferred. See the progress tracker for the checklist.


## ADR-009 — Counterfactual diagnosis with matched context interventions

**Phase 5** · Implemented and verified offline. Live intervention experiments are deferred.

### Decisions and tradeoffs

| Approved decision | Implementation and tradeoff |
|---|---|
| Hybrid candidate selection | Consider all supplied episodes for small contexts. For larger contexts, rank by token overlap with the task, observed calls, and tool errors, then apply a configurable cap. Excluded episodes and episodes without an evaluated singleton removal remain visible as unexplored. |
| Adaptive hierarchical search | Pilot group removals and split promising groups along candidate priority. Small contexts also schedule individual removals. Explicit groups and single-episode replacements are accepted. A pruned group can hide effects that cancel or depend on interactions. Group outcomes remain group evidence. |
| Adaptive paired allocation | Start each intervention with a configurable pilot, then extend promising comparisons up to the pair and total replay caps. Each pair matches model settings and seed. A positive exploratory interval can stop extension. Record every pilot, split, prune, extension, and skipped pilot. Cache hits still count against the logical replay budget. |
| Multi-metric scoring | Rank by task success gain first and weighted score second. The score combines success gain, operational and semantic failure reductions, and tool-call savings normalized by the larger count within each pair. Success weight must exceed the other weights combined. Report raw latency differences without letting noisy timing drive search. |
| Hybrid replay reuse | Cache only when the caller supplies a deterministic model identity that versions the script or model artifact. The key covers that identity, seed, model settings, corpus fingerprint, snapshot state and compatibility, profile, prompt, tools, task, evaluator, limits, context, and replay format version. Record each cache hit and source execution ID. Fresh independent trials never use the cache. |

### Reconstruction and evidence

`diagnose_trial` selects a failed drifted arm from an archived experiment and verifies the archived seed corpus. The replay builds a fresh payment environment, restores the pre-execution snapshot with the matching profile, validates the current tools against the source trace, and uses the recorded prompts and memory order. A removal or replacement edits that context directly, so no policy reruns or backfills a memory slot. Replacement text is caller supplied. Benchmark grading data reaches only the evaluator and replay fingerprint, and labels have no role in candidate selection. The original control is compared with the archived messages, outcome, termination, and final state fingerprint.

A versioned JSON diagnosis links the source experiment and trial, allocation decisions, intervention configurations, replay traces, metrics, ranked episodes, and unexplored episodes. Downstream repair and training can use the typed intervention records with their original context, paired outcomes, and cache provenance. A replay may fail to reproduce the source. This is recorded per control and does not silently remove pairs from the comparison.

The nominal paired success interval uses a bounded-difference Hoeffding interval when enough declared independent fresh pairs exist. Scripted repeats and cache hits contribute no independent observations. The interval is exploratory under adaptive selection and stopping. Confirm intervention effects in a separate prespecified experiment before generalizing or using them as confirmed training labels.

### Verification and limitations

- All 233 offline tests passed, including the 226 previously passing cases. The two live smoke tests were skipped. Ruff formatting and lint passed with cache writes disabled due to local disk pressure.
- Tests verified exact control reconstruction, grouped and individual removals, ordered replacement without backfill, hierarchy and budgets, adaptive extension, scoring, cache provenance and invalidation, isolation, and versioned report round trips. Synthetic sampling fixtures exercised uncertainty accounting.
- The current replay implementation supports archived payment experiments. The optional deterministic cache is in-process and depends on callers maintaining accurate model artifact identities. Effects are limited to the replayed context, and search can leave candidates and interactions untested.


## ADR-010 — Validated repair candidates and reversible overlays

**Phase 6** · Implemented and verified offline. Live repair validation is deferred.

### Approved design

| Decision | Implementation and tradeoff |
|---|---|
| Hybrid repair generation | Positive intervention evidence proposes suppression. Rules map observable payment contracts to canonical replacement facts and revalidate exactly matching episodes. An optional model proposes structured episode, action, fact ID, and claim tuples for ambiguous episodes. The engine accepts only a verbatim, verified fact and renders the replacement itself. This permits model-guided candidate selection while restricting the supported repair vocabulary. |
| Adaptive selection | Reserve the full holdout budget before screening. Pilot candidates on matched original and related tasks, eliminate gate failures, then extend the strongest surviving candidate while budget and round limits permit. Rank on original recovery, related-task results, and execution cost. Limitations include early elimination from noisy pilots and preference for candidates scored on fewer runs when evidence is sparse. |
| Targeted then held-out validation | Use disjoint task IDs and input pairs. Only the candidate selected from screening reaches the locked holdout. A failed holdout ends that repair attempt with no fallback selection. Acceptance requires recovery and configurable caps for newly failing tasks, added operational failures, tool calls, and optional latency. It also requires sufficient holdout exposures with successful unchanged controls. |
| Reversible overlays | Apply edits to the exact supplied episode in its original position and preserve the corpus. Suppression omits an episode without refilling the slot. Replacements and revalidation are scoped to the observed behavior version. A persisted SQLite event journal activates accepted reports, deactivates overlays, and rolls back the last active change without overwriting history. |

### Interfaces and isolation

`repair_memory` consumes a Phase 5 report and the archived failed drifted trial. The original validation uses a fresh snapshot restore for each arm. Related and held-out validation use the archived corpus and retrieval settings in isolated SQLite copies, and both arms start from the same resulting context before the overlay. The hypothesis model receives only assessed episode content, verified tool facts, and observed error codes. The evaluator alone consumes benchmark grading targets.

The repair directory contains a versioned JSON report with candidate provenance, allocation decisions, matched traces, and acceptance details. Its JSONL export links diagnosis interventions and repair validation pairs. It marks holdout rows as evaluation-only and omits final holdout decisions from exploratory rows. The report does not activate an overlay automatically. To apply one, activate the accepted report in an `OverlayJournal`, apply the journal to the retrieved context with the active behavior version, then supply the edited context through the runtime's fixed-memory entry point.

### Verification and limitations

- Ruff formatting and lint passed. Pytest reported 239 passed and 2 skipped, including all 233 previously passing cases.
- Scripted tests exercised verified and rejected model hypotheses, adaptive selection, replay budgets, held-out acceptance and rejection, insufficient evidence, replacement and suppression, revalidation, journal rollback, corpus preservation, and evidence serialization.
- Acceptance is specific to the tested tasks, corpus, behavior profiles, and model configuration. Scripted repeats do not establish statistical independence. The caller is responsible for holding out related task families and keeping the final suite untouched across repair attempts. Current verifiable replacement rules cover payment tool contracts. Live LLM repair generation and held-out validation remain deferred.


## ADR-011 — Confidence-weighted multi-task memory trust

**Phase 7** · Implemented and verified without PyTorch. Backend tests and experimental training are deferred until the full project is implemented.

### Approved design

| Decision | Implementation and tradeoff |
|---|---|
| Multi-task learning and embedding-aware MLP | A two-layer shared MLP feeds a bounded utility regressor and a three-action classifier. Inputs include cosine similarity and availability, corpus recency, context position, provenance kind, observed version agreement, and observable payment contract compatibility. Only numerical similarity enters the model. The compact representation loses nuanced language and interactions across episodes. |
| Confidence-weighted intervention supervision | A successful singleton removal provides evidence against reuse in that context. Worsening after removal supports reuse. Successful verified replacement supports revalidation and utility relative to that alternative. Conflicting directions mask utility and conflicting actions mask classification. Uninformative results, incomplete runs, unchanged contexts, cache duplicates, and group effects do not generate individual labels. Base confidence is low for scripted evidence, increases with distinct eligible independent pairs, and is multiplied by observed utility magnitude. Utility intervals are exploratory. |
| Grouped evaluation and train-only preprocessing | Connected components join task families, exact episode IDs and normalized content, diagnosis IDs, and caller-specified intervention families. Reserve repair holdout families and mask their audit outcomes. Assign groups with a seeded shuffle, then fit feature means and scales using only training data. Shared episodes can collapse many tasks into one connected group. Insufficient splits produce an explicit error. |
| Hybrid inference | Observable contract contradictions take precedence and withhold the affected episode for revalidation. A learned suppress decision requires high action confidence and sufficiently negative utility. Learned revalidation includes an episode only when its supported claim can be verified. Unknown or missing predictions, features, or checkpoint inputs fall back to reuse unless an observable rule applies. The trace records predictions, overrides, and retained context. Apply an approved repair overlay before passing fixed context to the trust policy. |

### Artifacts and verification

`dataset_from_reports` builds a versioned dataset from paired Phase 6 repair and Phase 5 diagnosis reports and the experiment archive. Callers supply task-family mappings and, when needed, broader intervention-family mappings. Use `dataset.model_dump_json()` to write the dataset for training. The dataset retains exploratory provenance and masks evaluation-only outcomes. Feature extraction uses the control instruction, supplied episode, archived corpus order, active contract, and optional embedder. Grader data is outside that feature path.

Training lazily imports PyTorch. The trainer uses confidence-weighted Smooth L1 and inverse-frequency, confidence-weighted cross entropy with separate target masks and configurable loss weights. Adam, seeded initialization and batches, validation early stopping, and the best checkpoint support reproducibility. Outputs include the input dataset, configuration, checkpoint, and validation and test metrics. The default device is CPU. Set `device` to `mps` or `auto` to use Apple Silicon acceleration when available. Exact reproducibility across backends is unverified.

The evaluation code measures action accuracy, macro F1, Brier score, calibration error, incorrect suppression, and utility RMSE. Neighbor baselines use intervention or observational outcomes. A counterfactual contract-rule baseline votes from training pairs. Matched downstream comparisons support memoryless, recency, similarity, version-aware, rule-based, and supplied learned policies. Downstream harmful filtering is a run-level paired measure. It does not identify an individual episode's causal effect. Predictive metrics alone cannot establish downstream reliability.

Ruff formatting and lint passed. Pytest reported 245 passed and 4 skipped. The skip list contains both live smoke tests and both optional PyTorch device tests. Dependency-free fixtures verified labels, confidence, splitting, metrics, policy precedence, trace and artifact round trips, and matched downstream evaluation. No learned model was trained and no experimental effectiveness was measured.

### Deferred commands

After the full project is implemented and storage is available, run from the repository:

```bash
uv pip install --python .venv/bin/python torch
uv run --no-sync pytest -v -rs tests/integration/test_trust_torch.py
uv run --no-sync python -m driftguard_evals.trust.training \
  artifacts/trust-dataset.json artifacts/trust-training
```

The final command expects a dataset exported from `dataset_from_reports` and a new output directory. Use `--config path/to/config.json` with a JSON `TrainingConfig` to select MPS and adjust training settings.


## ADR-012 — Resumable multi-environment experiments and functional SDK

**Phase 8** · Implemented and verified offline. Live studies remain deferred.

### Decisions and tradeoffs

| Approved choice | Implementation |
|---|---|
| Configurable local orchestration | Run matched pairs sequentially or with bounded worker concurrency. A SQLite run lease prevents concurrent coordinators for the same run ID. Trial pairs are checkpointed individually, and completed higher-level steps are reused. If a process stops before publishing a pair or a higher-level step, that incomplete unit can run again. |
| Multiple compact environments | Preserve payment fixtures and add inventory units, packs, argument renaming, per-call limits, combined drift, and an independent inventory evaluator. A shared adapter contract now supports experiment execution, replay, and validation across domains. The demo includes an unchanged control and a beneficial memory. Composed cases are assigned to held-out drift families. |
| Functional SDK | Functions accept environments, factories, evaluators, registries, and paths explicitly. Tool and adapter registration return new mappings. Callers must isolate effects, implement compatible snapshot restoration, and version adapter changes. |
| Declarative manifests | JSON is built in. Optional PyYAML uses safe loading. Registered names map to executable adapters defined by the caller. Manifests cannot import code. Resolved scenarios, configuration, input fingerprints, and adapter revisions are recorded for reproducibility. |
| Hybrid artifacts | SQLite indexes run status and completed steps. JSON preserves portable inputs, traces, results, and evidence. SHA-256 checks validate step receipts and archive files. The archive can rebuild its index after an interrupted commit. A hard stop can leave an unindexed diagnosis or repair output when the enclosing workflow step was incomplete. |

### Methodology and coverage

- Primary comparisons hold task instructions, initial state, seed corpus, model settings, and budgets constant across matched arms. Retrieval baselines differ in selection, rules use observable contracts and provenance, and observational or counterfactual models use their respective training evidence. Baseline comparison reports model calls, operation failures, tool calls, revalidation requests, suppression, and wall-clock latency. Scripted and cached outputs do not supply independent samples.
- Ablations include diagnosis-only removal, validated repair, learned decisions with rule overrides disabled, and learned decisions with the utility gate unavailable. The last two require a fitted checkpoint. Locked evaluation rejects tuning stages, overlapping task families, duplicate final inputs, and checkpoint/dataset inconsistencies.
- Optional controlled truth is used in reporting only. Detection precision and recall measure task-success regression flags. Diagnosis top-one accuracy requires beneficial intervention evidence for the ranked episode. Repair reports retain recovery and newly failing cases. Predictive calibration remains in the trust training artifact. Timing under concurrency includes contention and does not establish latency improvements.

### Verification

- Ruff formatting and lint passed. Pytest reported 253 passed and 4 skipped, including 245 previously passing cases. The skips are the two live Ollama smoke tests and the two optional PyTorch device tests.
- Offline tests exercised all four inventory drift families, the external SDK example, CLI configuration rejection, a mixed-domain workflow through repair and baseline comparison, resume after an injected failure, archive reindexing, and corruption detection.
- The scripted demo produced ten matched pairs, recovered its scripted inventory regression, and excluded deterministic runs from inference. These are engineering fixtures. Learned performance, cross-domain generalization, and model-based repair effectiveness have yet to be measured.

### Deferred execution

Once the project is implemented and storage is available, complete the Ollama and PyTorch installation and smoke tests in ADR-006 and ADR-011. Pull both local models and collect separate intervention corpora:

```bash
ollama pull qwen3:4b
ollama pull embeddinggemma
uv run --no-sync driftguard run examples/experiments/live-collect-inventory-units.json --root artifacts
uv run --no-sync driftguard run examples/experiments/live-collect-inventory-schema.json --root artifacts
uv run --no-sync driftguard run examples/experiments/live-collect-payment-units.json --root artifacts
uv run --no-sync driftguard assemble artifacts/trust-dataset.json \
  live-collect-inventory-units live-collect-inventory-schema live-collect-payment-units \
  --root artifacts --embedder ollama
uv run --no-sync driftguard train artifacts/trust-dataset.json artifacts/trust-training
uv run --no-sync driftguard evaluate examples/experiments/live-final.json --root artifacts
uv run --no-sync driftguard report live-final --root artifacts --format json
```

The final evaluation command includes baseline comparisons. Collection manifests specify prospective runs. A live model may show no regression, or evidence may be insufficient to form grouped splits. The dataset assembler and trainer report those conditions. Collect additional independent development evidence before training or changing acceptance criteria, and keep the final manifest locked.


## ADR-013 — Apache-licensed source release candidate and verification gates

**Phase 9** · Release preparation implemented and verified offline. Public release and live experiments remain pending.

### Approved choices

| Decision | Implementation |
|---|---|
| Apache 2.0 | Include the Apache Software Foundation license text, a project notice, and SPDX package metadata. Third-party dependencies and models retain their own terms. |
| GitHub source release | Keep the existing 0.1.0 package version, locked dependencies, and both CLI entry points. Prepare wheel and source distribution validation for source users. No upload pipeline or registry publishing configuration is required. |
| Markdown documentation | Keep the README, focused engineering guides, research report, and verification runbook in the source distribution. The runbook is the current entry point for deferred experiments. |
| CLI and notebook | Both execute the same walkthrough helper. The default is scripted and exercises matched drift, diagnosis, held-out repair validation, overlay activation, replay, and rollback. Live adapters require opt-in. |

### Verification and release boundaries

The core package retains Pydantic as its runtime dependency. PyTorch, notebook tools, and YAML support are extras, with Ruff and pytest recorded as development dependencies. GitHub Actions defines core checks on Linux and macOS and a manually dispatched PyTorch check. Live smoke tests remain separate from CI.

- Ruff formatting and lint passed. Pytest reported 256 passed and 4 skipped. The skipped cases were the optional CPU and MPS PyTorch tests and the live chat and embedding smoke tests.
- The scripted CLI walkthrough recovered the inventory failure and restored the original memory context on rollback. Notebook cells ran in a Python process without installing Jupyter. The export tool generated a Markdown table and SVG from verified scripted artifacts with an explicit fixture label.
- Offline builds produced the wheel and source distribution. Content checks verified license metadata and files, public modules, examples, and hygiene rules. With cached core dependencies, clean environments imported the SDK and ran both CLI entry points from the installed wheel and extracted source distribution. The installed wheel executed the packaged scripted benchmark using the source fixtures.
- Removed six bytecode entries from the Git index while preserving their local files. New ignore rules exclude generated databases, caches, checkpoints, secrets, and model files. Synthetic fixture outputs were inspected locally and remain outside the source distribution.

No optional dependencies or model weights were installed. No model was trained, no live experiment ran, and no public CI or publication was executed. Confirm the repository destination, run public CI after an approved push, and complete the applicable items in the [verification runbook](verification_runbook.md) before treating the candidate as a verified public release or reporting empirical results.

## ADR-014 — Deterministic memory trust as the default direction

**Decision approved** · The configured workflow now defaults to contract rules. The lower-level runtime keeps explicit policy selection. The nine-phase implementation history remains complete.

- Use the existing predictor-free `TrustPolicy(name="contract_rules")` as the primary configured trust policy. It requires neither a checkpoint nor a policy embedder. Preserve the no-policy and recency arms as measurement controls.
- Keep version-based exclusion disabled by default. A supported contradiction withholds an episode, while compatible and unknown claims remain available. The parser covers narrow canonical statements, and withholding a compound episode can lose useful identity. Evaluate that trade-off as preservation alongside success.
- The current `revalidate` trace action records a compatibility decision. The development verifier reads public simulator metadata and edits a structured clause. It has no production execution path or autonomous external verification capability.
- Preserve the PyTorch checkpoint path and related training interfaces as experimental opt-ins. The data are imbalanced across the grouped splits and no learned policy has been empirically trained or validated. Similarity and explicit lookup matched the tested verifier on observed task success.
- Retain independent repair validation, audit journals and rollback. Keep detector alerts, causal rankings, validated repairs and raw recovery as distinct endpoints.

The workflow manifest now exposes `trust_mode` (`rules` by default, `off`, or `experimental` with `trust_checkpoint` for development). Low-level `run_agent(..., trust_policy=None)` still applies no policy. The regression runner verifies equality of pre-policy retrieval context, so environment-specific contract decisions may legitimately produce different supplied contexts. The historical scripted demo explicitly selects `off` to retain its original unmitigated regression and repair illustration. Comparator arms continue to configure their policies independently.

The evaluation CLI implements the separate checkpoint-free [final protocol](final_evaluation_protocol.md), with sealed inputs, fixed arms and budgets, exact replay checks, and held-back preservation. The scripted run verifies the orchestration. Live evaluation remains subject to an authorized custodian’s binding and a separate launch approval.

## ADR-015 — Independent paired execution evidence

The developer approved separate outcome, behavior, invariant and operational evidence. Keep v1 reports and aggregate thresholds unchanged. Compute a versioned companion record from paired traces or archived trials on demand. Deterministic alignment reports positions and kinds of tool changes, with conservative ambiguity flags for repetitions. It cannot establish a cause. A lost task success or newly violated invariant signals a pair-level correctness regression. Missing checks remain incomplete. No composite weights are used.

Parse provider telemetry separately from request association. Prefer structured booleans while preserving conflicting log observations. The new parser is independent of the tagged research evaluator. Bounded pairwise diagnosis and staged live studies are approved directions pending separate execution approval. See [development evidence](milestone_1_baseline.md).

## ADR-016 — Bounded singleton-first memory removal

The developer approved bounded pairwise diagnosis. Omit `pair_limit` on `diagnose_trial` for the existing hierarchical allocator, including its group removals and adaptive extensions. Zero runs singleton pilots alone. A positive limit enables up to that many additional two-episode removals. These modes use fixed `min_pairs` rounds per contrast and cannot be combined with manual interventions. This separates the number of episode combinations from the number of replay rounds.

Reuse the existing observed candidate priority, ordered context edits, snapshot restoration, exact control check, cache and effect estimates. Abort on control mismatch before treatment. Pair only singleton removals that consistently failed with completed, operationally clean trials. Enumerate combinations lazily in candidate order up to the cap and remaining complete pilot budget. A joint finding requires successful clean treatments in every requested round. Interpret it only in that context. Neither individual responsibility nor preservation follows. Keep exploratory rankings separate from supported findings. Repair gates remain unchanged.

Trade-offs include order sensitivity, possible missed pairs, no search for higher-order effects and fewer repeats than adaptive extension may allow. Counts separate logical comparisons from cache misses. Deterministic caches supply no independent observations. See [offline diagnosis study](milestone_1_diagnosis.md).

## ADR-017 — Gated live development pilot

The developer approved a local feasibility batch before a larger development comparison. [D1](live_development_protocol.md) fixed the execution order, budgets, healthy control, eligibility and denominators before chat inference. The implementation uses the existing runtime, ledger grading, paired comparison, optional removal findings and related-task validator. Model inputs contain instructions, directory, tools and notes only. Report observed task loss separately from its cause. Do not diagnose a semantic change when the baseline already failed. Gate failure ends this study without replacing cases. See [pilot results](live_development_results.md).

## ADR-018 — Close Milestone 1 engineering with live evaluation deferred

Developer approved closure following [D1](live_development_results.md). Preserve the scripted evidence and failed feasibility gate separately. There was no eligible live counterfactual intervention. Further frozen testing is deferred. Retain open research questions in the [roadmap](productization_roadmap.md). The external benchmark architecture is a proposal pending a separate decision.

## ADR-019 — Observe externally controlled retail executions

The developer approved 1A, 2C and 3B. Pin Sierra τ-bench v2.0.0 English retail for reproducible native grading at the cost of format coverage. Read local results first and optionally observe database hashes during execution. This keeps benchmark dependencies isolated while leaving unrecorded effects unknown. Use small typed external records and share pure operation alignment. This avoids a runtime dependency and preserves evidence gaps. The importer cannot reconstruct replay state. See the [verification guide](tau.md).

## ADR-020 — Direct callable tests and immutable local references

The developer approved 1B, 2A and 3A. Use driftguard-evals, driftguard_evals and the driftguard command. Existing checkout imports must migrate because two other distributions supply the old namespace. Synchronous functions own execution, while a separate evaluator controls verdicts and invariants. Typed operations share the external observation record and existing deterministic alignment. No synthetic replay state is created.

Publish complete approved references as versioned JSON with a suite-local key, a content digest and atomic pointer replacement under a single writer lock. A separate explicit opt-in admits reviewed scored failures so persistent failures and improvements remain visible. Tests never publish. This trades multi-host coordination for simple local operation. See the [guide](getting_started.md).

## ADR-021 — Passive recording and offline inspection

The developer approved 1A, 2A and 3A. [Portable v1](portable_traces.md) uses one bounded, sealed JSON document per execution. Baseline and test observe the existing grading path with optional case-local instrumentation. Keep all requests before alignment, including budget-rejected batches and skipped suffixes. Public replay reads observations only. Internal research replay retains its restoration, model and intervention prerequisites. Atomic publication avoids exposing a half-written trace but cannot recover an unpublished in-memory buffer after a crash.

## ADR-022 — Local observability from recorded artifacts

Approved Milestone 5 choices 1A, 2A and 3A. Validate portable traces on demand and reuse lifecycle resolution and comparison. This avoids agent reruns and confines timing to the work observed now. Unrecorded operations and model usage remain unknown.

Use independent OpenTelemetry roots linked from the comparison, OpenInference kinds and bounded DriftGuard evidence fields. Consumers must follow links across traces. The optional SDK owns an isolated provider. The CLI delegates to it. A direct loopback HTTP request with the standard OTLP encoder gives explicit control over redirects, credentials and acknowledgement handling at the cost of a single supported endpoint and no retries. See the [integration guide](observability.md).

## ADR-023 — Public consumer regression workflow

Approved Milestone 6 choices 1A, 2A and 3A. Separate preflight, candidate and grading jobs protect the evaluator from PR Python at the cost of repeated trusted setup. Carry a bounded public cart answer via job output. Validate the run association and strict data shape in the grader, then reuse the installed regression CLI. This avoids processing candidate archives. The fixed adapter grades the returned answer and treats operations as claims. A public deterministic key makes fixtures reproducible. Independent policy and digest pins establish trust. Protected keys and arbitrary agent protocols remain deferred. See the [consumer guide](consumer_ci.md) for enforcement requirements.

## ADR-024 — Distribution exclusions and verification

Milestone 7 reproduced an incomplete wheel when uv built under a directory named artifacts. Scope the artifacts exclusion to the package root and each included subtree. Preserve exclusions for private data and inspect both distributions before installation. See the [reproduction and release checks](release_review.md#distribution-checks). No evaluator or runtime behavior changed.
