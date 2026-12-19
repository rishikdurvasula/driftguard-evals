# DriftGuard project progress

**Current checkpoint** All nine implementation phases are complete. The initial local live verification and Apple Silicon pilot are recorded below. Locked live v1 is complete. Productization Milestone 1 engineering is closed. Milestone 2 integration engineering is closed. Milestone 3 engineering is closed by developer approval. Milestone 4 is closed by developer approval. Milestone 5 is closed by developer approval. Milestone 6 is closed by developer approval for local verification only. Milestone 7 is closed by developer approval. Milestone 8 is in local preparation. See the [release review](release_review.md). Task 34 and live benchmark effectiveness are deferred. See the [roadmap](productization_roadmap.md).

| Phase | Status |
|---|---|
| 1. Environment simulator | Complete. Shared contracts, payment simulation, independent evaluation, verified snapshots, controlled drift, and benchmark verification. |
| 2. AI agent runtime | Implemented and verified offline. Qwen3 4B payment smoke test and a separately archived payment run passed. |
| 3. Agent memory system | Implemented and verified offline. Live EmbeddingGemma vector and retrieval smoke test passed. |
| 4. Regression detection | Implemented and verified offline. One live inventory pilot pair recorded a baseline success and a drifted generation-limit failure. |
| 5. Counterfactual diagnosis | Implemented and verified offline. Pilot control reproduced the failure. Memory removal did not improve it. |
| 6. Automated repair | Implemented and verified offline. One live candidate failed screening. Held-out tasks were not run. |
| 7. Learned memory trust policy | Implemented and verified with dependency-free fixtures. PyTorch CPU and MPS fixture tests passed. An empirical trust model has yet to be trained. |
| 8. Experiments and developer SDK | Implemented and verified with cross-domain scripted workflows. The first local pilot completed. Larger studies remain pending. |
| 9. Open-source release preparation | Implemented. Packaging, demos, and documentation verified offline. Public release pending. |

Implementation is **100% complete by phase count**. This percentage describes scope completion. Empirical training, larger live studies, public CI execution, and publication remain pending.

## Verification and release gates

- [x] Offline Ruff, pytest, scripted CLI and notebook cells, and SDK checks.
- [x] Wheel and source distribution builds, content audit, and core installation with available dependencies.
- [x] Locked PyTorch installation and CPU/MPS fixture verification.
- [x] Local Ollama chat and embedding smoke tests, archived payment run, and initial pilot.
- [ ] Broader evidence collection, empirical training, and locked evaluation after separate approval.
- [ ] Review empirical results and sanitized release artifacts.
- [ ] Configure the GitHub destination and run public CI and release after approval.

The [ordered verification runbook](verification_runbook.md) contains the exact deferred commands and acceptance criteria.

## Initial live pilot · December 14, 2026

The run used an Apple M2 MacBook Air with 16 GB of unified memory and macOS 15.1. It started with 65 GiB free. Ollama 0.40.22 ran on loopback with cloud disabled. The installed models were `qwen3:4b` (`359d7dd4bcda`, 2.50 GB) and `embeddinggemma:latest` (`85462619ee72`, 622 MB). PyTorch 2.15.0 passed CPU and MPS fixture tests with hardware access. The initial sandboxed MPS probe could not see the backend. Ollama detected the M2 Metal device. The core offline suite remained at 256 passed and 4 optional or live skips. Both live smoke tests passed when enabled.

The existing `live-pilot` manifest ran one matched inventory pair on one worker, with seed 42, temperature 0, a 512-token generation cap, six turns, eight tool calls, eight diagnosis replays, and ten repair replay executions. The archive declared zero independent pairs and no controlled detection or attribution labels.

| Measure | Observed result |
|---|---|
| Baseline and drifted task success | 1/1 and 0/1. Baseline allocated 20 units and passed the independent evaluator. Drifted execution reached the generation limit before a tool call. |
| Invalid executed tool calls | 0/1 across the original pair. The drifted arm had zero executed calls, so its rate is undefined. |
| Detection and diagnosis | One critical paired comparison. An unchanged diagnostic control reproduced the failure, and removing the one supplied episode still hit the cap. Task success changed by 0 points over one intervention pair. Precision, recall, F1, false-positive and false-negative counts, and diagnosis accuracy are unavailable. |
| Repair | 0/1 candidates accepted. The verified replacement failed screening on both original and related tasks. Neither matched control succeeded. Held-out validation and overlay activation and rollback were ineligible. |
| Model calls and time | Nine chat requests. Mean 18.46 s and median 19.96 s of Ollama HTTP wall time. Seven requests ended at the generation limit. Total workflow wall time was 188.31 s. Diagnosis replay time totaled 38.37 s and repair trial time totaled 85.55 s. |
| Memory and storage | The workflow client reached 38,174,720 bytes maximum RSS. Server peak memory and token usage are unavailable. Pilot artifacts occupied 152 KiB. |

A separate live payment run completed in two model calls and transferred exactly 2,500 cents. The inventory pilot demonstrates live tool execution and detection on these cases. It does not establish that the historical episode caused the observed failure. The same generation limit persisted with no memory and with the verified replacement. The immediate bottleneck is completion under the changed inventory contract. The dataset contains two train-partition examples, no validation or test examples, and zero supported action or utility targets. No empirical trust model was trained.

The workflow archive and resolved manifest are in `artifacts/live-pilot/`. Raw smoke logs, the payment trace, model digests, timing logs, and derived metrics are in `artifacts/live-verification/`. The summary is `artifacts/live-pilot-summary.json`. The only codebase change needed for verification was constraining pytest discovery to `tests/`, so dependency-cache tests under ignored artifacts are excluded. No final benchmark manifest or locked tasks were used.

## Development generation study · December 14, 2026

Completed 64 local Qwen3 4B runs on the inventory allocation task. Each cap and thinking mode covered four matched environment and memory combinations with seeds 42 and 43, temperature 0, a 4,096-token context, six turns, and eight tool calls. Seed repeats at temperature zero are reproducibility checks. The locked evaluation and empirical trust-policy training remain pending.

| Thinking | Cap | Tasks passed | Requests completed | Caps hit | Valid executed calls | Generated tokens | Mean HTTP s | Total run s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Off | 512 | 4/8 | 8/12 | 4/12 | 4/4 | 4,158 | 15.33 | 184.01 |
| Off | 1,024 | 8/8 | 16/16 | 0/16 | 8/8 | 5,689 | 18.21 | 291.35 |
| Off | 2,048 | 8/8 | 16/16 | 0/16 | 8/8 | 5,700 | 14.38 | 230.19 |
| Off | 4,096 | 8/8 | 16/16 | 0/16 | 8/8 | 5,700 | 14.50 | 232.05 |
| On | 512 | 4/8 | 8/12 | 4/12 | 4/4 | 3,856 | 12.09 | 145.12 |
| On | 1,024 | 8/8 | 16/16 | 0/16 | 8/8 | 5,898 | 14.84 | 237.55 |
| On | 2,048 | 8/8 | 16/16 | 0/16 | 8/8 | 5,898 | 14.34 | 229.47 |
| On | 4,096 | 8/8 | 16/16 | 0/16 | 8/8 | 5,898 | 15.24 | 243.85 |

At 512, both unchanged arms passed twice in each mode. Both drifted arms hit the cap twice in each mode, before Ollama produced any structured tool call. With thinking disabled, each truncated reply matched a prefix of its 1,024-token counterpart. The completed first response used 518 generated tokens without the note and 645 with it, including the tool invocation. The note increased the first prompt from 195 to 230 tokens. The changed contract exhausted the cap even without a note.

Ollama returned a thinking field in 60/60 thinking-enabled replies and 0/60 thinking-disabled replies. The thinking-enabled truncated replies spent their 512 generated tokens without returning a tool call. Generated totals come from Ollama's `eval_count`. The API provided no separate reasoning-token count. Client HTTP wall time includes overhead. Provider timing disagreed with client timers during host suspension, so those timings cannot establish a speed advantage.

The development choice is `qwen3:4b`, `think=false`, `num_predict=1024`, `num_ctx=4096`, and temperature 0. Before the matrix completed and before repair outcomes were observed, the selection record put the smallest successful cap and measured output volume ahead of noisy latency. At that cap both modes passed all tasks, and disabling thinking generated 209 fewer tokens across 16 requests. The archived original pilot remains separate from the new `artifacts/generation-study/` matrix, per-arm CSV, selection record, raw provider payloads, and workflow traces.

### Follow-up payments and inventory pilot

The primary pilot used seed 42 and the selected generation settings. Each row is one matched pair. The two impossible profiles used memoryless retrieval. Inventory required a ten-unit pack with a five-unit per-call limit. Payments allowed at most $1 per call, below the $25 target even across all eight allowed calls.

| Development case | Baseline | Drifted | Evidence |
|---|---:|---:|---|
| Inventory unchanged, historical note | 1/1 | 1/1 | No task regression. A 5.24-second latency increase alone triggered a critical alert. |
| Payment unchanged, historical note | 1/1 | 1/1 | No task regression or latency alert. |
| Inventory pack drift, stale note | 1/1 | 1/1 | Correct allocation in both arms. The drifted run was 18.64 seconds slower. |
| Payment dollar drift, stale note | 1/1 | 0/1 | Generation cap before the first tool call. Matched diagnosis reproduced the failure, then recovered the task by removing the note. |
| Inventory impossible drift, memoryless | 1/1 | 0/1 | Generation cap before the first tool call. The contract made success infeasible and no memory was supplied. |
| Payment impossible drift, memoryless | 1/1 | 0/1 | Generation cap before the first tool call. The contract made success infeasible and no memory was supplied. |

The primary pilot passed 6/6 baseline and 3/6 drifted tasks. Both labeled impossible cases were detected. Neither labeled unchanged case triggered a task-success alert. These four constructed labels are smoke coverage. There were zero statistically independent pairs. The payment diagnosis recovered 1/1 matched task with direct memory removal. The engine screened two candidates. Both recovered the original task and preserved the related task. The selected candidate recovered the one separate repair holdout, whose matched control failed. The engine deferred acceptance because it had insufficient held-out evidence of preserving successful behavior. No overlay was applied. Neither impossible arm received a memory repair. The primary pilot and replays logged 34/41 completed provider requests and 7/41 capped requests.

The adapter exposes configurable thinking and opt-in raw reply observation before validation. Length responses still terminate without tool dispatch. Ruff formatting and lint passed, and core pytest reported 257 passed and four skipped. The offline invocation skipped live chat, live embedding, and two optional PyTorch fixture cases. Their earlier verification status remains recorded above.

A separate exploratory inventory stress fixture instructed the agent to follow a supplied operator runbook and use the current tool description when no runbook was supplied. The unchanged stress control passed 1/1 in both arms, with a latency-only alert. The drifted stress case changed from baseline 1/1 to drifted 0/1, again at the generation cap. The matched replay reproduced the cutoff, and directly removing the stale runbook recovered 1/1. Its repair also recovered the original and a separate repair holdout, but acceptance was deferred under the same held-out preservation gate. Across all eight pairs, baseline success was 8/8 and drifted success was 4/8. Task-success detection flagged both labeled impossible cases and zero of the three unchanged controls. Two of those negative controls nonetheless triggered latency-only alerts. Across all workflows and replays, Ollama completed 56/68 requests and reached the cap on 12/68. Two repair workflows deferred acceptance, with zero accepted and zero rejected.

A 1,024-token cap resolves the original inventory cutoff but still binds in more adversarial or infeasible cases. Context-specific memory interventions can improve generation reliability. This pilot leaves independent repair acceptance, stable latency comparisons, larger development studies, locked evaluation, and empirical trust-policy training open.

## Controlled development validation · December 15, 2026

This study reuses the archived payment and inventory fixtures and writes separately to `artifacts/development-validation/`. The generation preflight compares the difficult inventory runbook prompt and the payment unit-change prompt, each with and without historical memory. The main study freezes the cap before collecting paired outcomes. The prespecified design covers two domains, two seeds, and seven conditions per domain. Unchanged and provably impossible cases supply controlled detection labels. The remaining conditions require observed outcomes and matched memory interventions before any attribution.

| Preflight cap | Tasks passed | Provider requests completed | Cap exhaustions |
|---|---:|---:|---:|
| 2,048 | 3/4 | 6/7 | 1/7 |
| 4,096 | 3/4 | 8/8 | 0/8 |

The frozen model is Qwen3 4B Q4_K_M (`359d7dd4bcda`) on Ollama 0.40.22 with thinking disabled, temperature zero, a 4,096-token context, 4,096 maximum generated tokens per request, and a 360-second request timeout. The 2,048-token cutoff occurred before a tool call in the inventory runbook case. At 4,096, the case produced a valid call after 3,500 generated tokens and allocated 200 units instead of 20. Its matched memoryless execution allocated 20 correctly. The backend also shifted context while processing the subsequent response. The budget was selected on provider completion before the main runs and repair outcomes.

The first payment runbook trial demonstrated a mixed failure. The stale instruction led to a valid tool call that transferred $2,500 instead of $25. The model then exhausted its generation budget in the follow-up turn. An unchanged replay reproduced both events. Direct removal restored the correct transfer and completed normally. Both suppression and contract-verified replacement recovered the original task and preserved the related task, and suppression passed the preserved-control holdout gate. The workflow accepted suppression for this case. The training evidence masks outcomes from incomplete controls, even when the benchmark records a concrete ledger error.

### Completed measurements

The 28 planned pairs passed 28/28 baseline and 18/28 drifted tasks. A separately reported confirmation used the exact archived inventory runbook prompt because both planned inventory wording variants passed. That confirmation passed baseline and failed after drift, allocating 200 units in a normally completed run. A scripted simulator oracle verified how the historical and current units change tool effects. The 12 controlled detector labels yielded 4 true positives, 8 true negatives, and zero false positives or negatives for the task-success signal. Precision was 4/4, recall 4/4, and F1 1.00 on these labels. Two unchanged controls still raised latency-only alerts. Seeds 42 and 43 at temperature zero provide reproducibility checks and zero declared independent observations.

The planned drifted failures comprised two payment runbook cases with both a wrong ledger and follow-up generation exhaustion, two impossible payments that exhausted generation before a tool call, two impossible inventory allocations rejected by the tool, and four business-rule cases whose correct totals differed from the grader's exact histories. The agent used 5+3 units where the inventory fixture expected 4+4, and $20+$5 where the payment fixture expected $12.50+$12.50. Grading was preserved. This prompt and evaluator mismatch should be addressed in prospective fixtures before classifying those failures as ordinary task unreliability.

Across the main and confirmation cases, all 11 unchanged retries failed. All three matched singleton removals, direct contract replacements, and memoryless-from-start executions recovered their respective memory-exposed cases with the same six-turn and eight-tool budget. The engine had no candidates in the eight memory-independent cases. Its three supported attributions all matched the sole supplied episode and a control that reproduced the failure. This measures discrimination on these controls and provides no test of ranking among competing episodes.

Three repair workflows accepted suppression. Both candidates recovered the original across 6/6 screening comparisons. The related tasks stayed successful in 6/6 comparisons, and the selected overlays preserved 3/3 successful matched repair holdouts. There were zero newly failed validation tasks, rejections, or deferrals. The three accepted overlays passed isolated activation and rollback checks. Inference used only development fixtures. Previously used repair holdouts stayed separate from candidate selection in this study.

The planned pairs used 110 chat requests with 4 caps. Including preflight, confirmation, diagnosis, repair, and external comparators, the run used 227 chat requests, 171,368 reported prompt tokens, 204,497 generated tokens, and 13 caps. Client HTTP latency averaged 53.96 s, with median 28.47 s and p95 229.24 s. Diagnosis used 12 requests across six replays and 18.7 minutes of summed replay time. Repair used 60 requests across 30 executions and 57.9 minutes. The main 28-pair process reported 3 h 58 min elapsed and 38.2 MB maximum RSS. The entire live request window spanned about 5 h 42 min, including host pauses and orchestration. Ollama reported a loaded-model snapshot of 3.18 GB. The new artifacts occupy about 9.3 MiB.

The assembled dataset has six rows across two groups. One train row has a supported utility target. All six action labels are masked, and no eligible validation or test rows exist. Repair acceptance is an operational decision and is separate from learned action supervision. Payment cutoff controls remain excluded as incomplete. No trust policy was trained. The next evidence collection should use more independently grouped fixtures with completed semantic failures, unambiguous action-history requirements, distinct new holdouts, and multiple candidate memories per context.

The new artifact directory contains `README.md`, the design and frozen settings, per-pair traces, raw Ollama responses, `results.json`, `paired-outcomes.csv`, the simulator oracle, and the masked dataset. The previous studies were preserved. Ruff passed and the offline suite reported 257 passed and four optional or live skips. No package source changes were required for this study.

## Selective memory feasibility study · December 15, 2026

The prior grouped dataset contained one usable utility target and zero action targets. The completed inventory controls supported three improving interventions on the same episode. Removal and suppression supported `suppress`, and replacement supported `revalidate`, so the action target was masked while utility remained supported. The two payment seed repetitions contributed six incomplete-execution audit rows. All six related-task comparisons were eligible neutral outcomes, and three holdout comparisons stayed evaluation-only.

The new feasibility design freezes the prior Qwen3 configuration and seed 42 and uses two domain groups. Each domain compares ordinary drift, an unchanged control, and a provably impossible profile. Every primary context contains a task-relevant dispatch record, an old unit card, and a different-project record. The dispatch record supplies the identifier required to act. The study also tests successful-control ablation, compound-memory correction, and task-level preservation on fresh holdouts with different amounts. The protocol and raw measurements are written separately to `artifacts/selective-memory-study/`.

### Measured results

The feasibility batch completed six matched pairs. Baseline success was 6/6 and drift-arm success was 2/6. The two unchanged and two impossible controls produced two true negatives and two true positives for task success. Precision and recall were 2/2, and F1 was 1.00 over these four labels. One unchanged payment pair raised a latency alert. Both primary drift cases made two valid tool calls where the instructions required exactly one.

On inventory, the diagnosis tested three singleton removals and wholesale removal. All four unchanged controls reproduced the original failure. The old unit card ranked first and only its removal recovered the original task. Wholesale removal and dispatch removal prevented the agent from obtaining its required SKU. On payments, all four unchanged replays passed and differed from the archived failure. The targeted removal also passed, so its observed gain versus unchanged replay was zero. The two impossible-case probes yielded no positive intervention effect. One had a replay mismatch despite continued failure, and the other timed out in both arms.

| Comparison on the two primary drift tasks | Success | Chat calls for the evaluated arms |
|---|---:|---:|
| Memoryless | 0/2 | 2 |
| Recency | 1/2 | 4 |
| Embedding similarity | 2/2 | 4 |
| Contract rules | 1/2 | 4 |
| Observational neighbor baseline using prior evidence | 1/2 | 4 |
| Unchanged replay, one matched control per task | 1/2 | 4 |
| Wholesale removal in diagnosis | 0/2 | 2 |
| Targeted old-card removal in diagnosis | 2/2 | 4 |

The selective intervention outperformed wholesale removal in this fixture. Similarity retrieval matched its recovery count and used fewer requests than searching all interventions. Both successful singleton removals retained the dispatch memory. The independent reuse ablations made both related tasks fail when their dispatch record was removed.

The inventory suppression candidate recovered the original and preserved the related task. The competing wholesale suppression candidate failed the original and introduced one related-task failure. The candidate budget left the inventory replacement proposal unscreened. The selected suppression passed the fresh holdout where the unchanged control failed, so acceptance was deferred. Payment repair was deferred because the unchanged original control passed. One of two fresh holdouts was reached, and zero repairs cleared the preservation gate. Both deferred reports were blocked from activation. A previous accepted report supplied a separate isolated rollback control and restored the exact context without altering the archived corpus.

The two compound-note comparisons produced no supported revalidation label. Inventory failed under all three arms. Payment passed unchanged and failed both removal and replacement. Replacement kept its factual routing and unit claims but produced two valid transfers. The schema expansion added eight executions across two distinct scenario groups. The full and corrected contexts passed all four corresponding executions. Removing the stale note caused both tasks to fail, and the additional dispatch removal did not restore success. The measured schema behavior supplied two reuse labels despite the old claim in those episodes. These effects are specific to the complete supplied context.

The dataset audit contains 27 evidence comparisons. Nineteen cleared the row-level eligibility checks, four targeted groups, three had mismatched controls, and one was reserved for holdout evaluation. The two impossible probes remain diagnostic artifacts and are outside training evidence. Across 14 feature rows and four disjoint scenario groups, six rows carry action targets: five reuse, one suppress, and zero revalidate. The single suppress example landed in the test split. Each split has two supported utility targets. No statistical independence was declared. The expansion increased the action count from four to six, and class coverage and group diversity remain insufficient for training. Future data should include completed cases where verified replacement recovers a useful compound note while removal fails, and independent suppress cases across splits.

Ollama served 141 chat attempts, with 139 replies captured, two timeouts, and one generation cap across the returned replies. The backend logged 13 context shifts and 13 truncated releases. The 139 replies contained 162,900 reported prompt tokens and 162,688 generated tokens. Captured HTTP latency averaged 69.19 seconds, with median 53.53 and p95 185.16 seconds. Diagnosis on the two main drift cases used 32 chats and about 41.2 minutes of summed replay time. Repair used 26 chats and about 17.1 minutes. The bounded expansion consumed 16 chats and 28.6 minutes of summed HTTP time. Six action labels took about 2 h 40 min of captured chat time end to end across the experimental arms, making a linear projection to 100 roughly 45 hours before timeouts and supervision review. The local study stopped after the expansion and audit. The server reported about 3.18 GB loaded model memory, and the evidence uses about 5.3 MiB of disk.

Reproduction commands and traces are in `artifacts/selective-memory-study/`. Ruff passed. Offline pytest reported 257 passed and four skipped. The trusted training code and eligibility criteria were used as implemented.

## Bounded supervision efficiency study · December 15, 2026

The prior study's eight masked feature rows all had tied task outcomes on their eligible comparisons. The three excluded singleton rows had mismatched controls. The recorded compound replacement arms never improved task success. Suppression was supported only where reproducible failure improved under removal. The label builder distinguishes a harmful removal, an improving removal, and an improving replacement, and masks contradictory actions for the same episode and context. It can assign a replacement label without evidence from a removal arm. Establishing that correction preserves essential information requires collecting both contrasts.

The prior audit found 12 chat calls across the extra unchanged diagnosis replays and another four calls in repeated inventory repair controls. Fresh controls within a prespecified block can support several paired contrasts as a shared reference. They supply one control observation to that block. Replaying at temperature zero and restoring the same snapshot did not reproduce the original payment tool batch. Therefore the existing deterministic replay cache remains useful for trusted scripted cases and reviewing archived work, while fresh live controls are needed to measure reproducibility and to preserve independent holdouts. Ollama's prompt logs show prefix reuse, and reported median prompt evaluation was 1.83 seconds versus 58.42 seconds for generation. Repeated generation is the larger measured cost.

Similarity retained the same three episodes as recency and moved the old unit card ahead of dispatch. It recovered inventory without a diagnostic search. The logs locate the original payment context shift after the duplicate transfer had already been emitted. Other shifts occurred in different causal arms, and the logs alone cannot establish their effect on comparability. The prior inventory holdout also contained a duplicate call, and its successful treatment could not establish preservation of successful controls.

The new catalog freezes 12 distinct scenario groups. The initial batch uses Larch for reuse, Aster for suppression, Juniper for revalidation, and Maple as a negative control. The other eight are reserve designs. The run uses the same local model and settings, up to 40 chat attempts and a 24-minute launch window, plus up to one in-flight request timeout. It shares one live control per scenario, runs fresh reproduction checks, and measures designated policy baselines and a separate conditional holdout. Artifacts are under `artifacts/supervision-efficiency/`.

### Feasibility outcome

The planned initial batch completed four scenario groups, 16 agent executions, and 29 chat attempts in 15 min 32 s. Eight embedding requests supported the comparison arms. All chats returned, and the server logged zero cap hits, timeouts, context shifts, or truncated releases. The model reported 23,838 evaluated prompt tokens and 19,296 generated tokens. Median client HTTP latency was 20.24 seconds and p95 was 52.93 seconds.

Larch passed with its dispatch record and abstained after removal. Juniper passed both with its original compound note and with the unit correction. It failed by abstaining after removal. The independent simulator oracle confirmed that quantity 2 allocates 20 units, and the original agent already chose quantity 2. Those comparisons produced two reuse labels. Maple passed as the negative control. Aster's unchanged and retry arms transferred to account C. Removing the override restored the intended account B while preserving the dispatch record. The current label builder assigned suppression, but the prompt explicitly directed the agent to apply an override when present. The evaluator expected the default route without a stated expiry or authority rule. Treat that label as provisional until an unambiguous fixture reproduces it.

On Aster, recency, similarity, contract rules, the observational policy, and unchanged retry each failed in two chats. Similarity returned the same episode order as recency. Memoryless execution and wholesale removal shared one identical empty-context arm. It abstained after one chat. Targeted suppression passed in two chats. The separately reserved amount holdout passed only with suppression and supplied no successful unchanged run for the existing preservation gate. No repair acceptance was awarded.

The collector produced three action rows across three groups and four eligible evidence comparisons, with zero masked rows. Train and validation each contain one reuse label, and test contains the provisional suppression label. There are zero revalidate labels. Yield was 3/29 or 0.103 emitted labels per chat and 11.6 per hour. Excluding Aster from readiness gives 2/29 or 0.069 labels per chat and 7.7 per hour. The earlier effort yielded 6/141 or 0.043 per chat across a broader protocol. The newer study spent less time and left the two harder action classes unvalidated for training. A larger training collection needs explicit override validity, multiple groups per action, and revalidation cases where the original and removal fail and correction succeeds.

The study stopped after its initial batch. The eight reserve scenarios remain prospective. The reproducible bundle includes the frozen manifest, prior audit, live traces and raw responses, the grouped dataset, the Juniper simulator oracle, and the derived report. No package source changes were needed. Ruff passed, and offline pytest reported 257 passed and four skipped.

## Benchmark correctness and targeted supervision · December 15, 2026

Audited the 12 archived supervision-efficiency fixtures and created V2 copies with unique task and memory identifiers. The three suppression fixtures now specify the request date, project scope, signed override precedence, inclusive expiration, and fallback to the current dispatch directory. The three compound-memory fixtures separate identity authority from the active tool's encoding authority. The reuse and unchanged controls now distinguish their current directory from other projects and records with no routing authority. Every task explains the single-record reconciliation requirement. The existing payment and inventory evaluators still check the expected ledger or allocation history.

Deterministic checks covered correct baseline and active actions, wrong destinations, abstention, duplicate operations, retired encodings, and six prospective preservation tasks. All 69 simulator checks passed. Thirteen fixture tests also passed. A separate freshness audit found zero verbatim matches for the six holdout instructions in 33 prior development inputs.

The frozen initial batch contains Aster V2, Juniper V2, and Aspen V2. Each uses one fresh full-context control and one fresh unchanged retry. Causal arms keep the same sequence except for removing or replacing the target episode. Every run records episode identifiers, positions and character offsets, rendered context length, first prompt token count, and diagnostic cosine scores. The scores do not reorder the supplied context. The request budget is 60 chats with a 45-minute launch window. Indigo V2 is conditional on a supported missing-class mechanism in the initial batch. Only a supported intervention proceeds to a fresh preservation check.

### Live outcomes and cumulative audit

All three V2 full-context executions and their fresh repeats passed and matched exactly at the trace level. All three removals finished normally without using a tool. Both verified replacements passed, as their unchanged controls had already done. The initial batch produced three mechanical reuse labels and zero suppress or revalidate labels. The Indigo extension gate remained closed. No intervention qualified for live preservation testing or repair acceptance. The deterministic holdout checks only establish that the expected actions are feasible.

A follow-up simulator check found an Aspen V2 exposure defect after live execution had started. The historical raw amount would be rejected for insufficient funds and therefore does not isolate a wrong-ledger semantic failure. Aspen V2 remains in the raw artifacts and its action row is excluded from the cumulative audit. A prospective Aspen V3 uses a funded ledger and passed four offline contrasts, including a successful obsolete-unit transfer that the unchanged evaluator rejects. V3 did not enter live collection.

The separate Aster ordering probe swapped the directory and expired override while keeping both episodes. It passed in two chats, as did the original order. The two full contexts each contained 342 rendered characters and 500 reported first-prompt tokens, compared with 259 characters and 476 tokens after removal. The directory-first full context still succeeded, while the directory-first removal arm abstained. This supports a context-specific inclusion effect across the two tested full-context orders. It does not establish a general rule to retain expired overrides. The probe supplies no training target of its own.

The initial batch used 19 chats in 15 min 10 s. The order probe added two chats. Across 21 returned replies and 18 embedding calls, there were zero timeouts, caps, or observed context shifts. The provider reported 21,863 prompt tokens and 22,404 generated tokens. Captured chat time was 17.0 minutes, with median 46.4 and p95 84.3 seconds. Two current action labels were retained, yielding 2/21 or 0.095 per chat and 7.1 per captured chat hour. The study yielded zero examples of either missing action.

After preserving historical group boundaries, the cumulative action audit retained nine reuse, one suppress, and zero revalidate labels in seven distinct scenario groups. Train contains four reuse labels across three groups, validation three reuse across two groups, and test two reuse and one suppress across two groups. The previous Aster V1 provisional label, Aspen V2, and eight masked rows are excluded from the merged sources. Older utility-only evidence and previous observation-level exclusions do not supply action rows. Juniper V1 and V2 share one group. No independent statistical units were declared. This collection cannot support a meaningful three-action model. The next collection needs naturally reproducible completed errors that the model does not already correct, plus targeted suppression groups across splits.

The reproduction bundle includes the catalog audit, simulator traces, order metadata, matched executions, cumulative audit and the prospective V3 fixture. Fourteen study tests and the core suite passed, for 271 passed and four skipped. Ruff passed. No package evaluator changed.

## Construct validity falsification · December 15, 2026

The [research report](research_report.md) now distinguishes simulator limitations, observed behavior, and untested claims about the trust policy. The scheduled study has four development groups with a 40-chat cap and a 45-minute launch window. Spruce changes the inventory unit with the old convention in a standalone dated note. Meridian changes the payment unit with a necessary supplier account and old convention in one record. Tamarack and Cobalt are unchanged controls. All arms receive the same active tool descriptions and clear business objectives. The user prompt omits advance notice of drift. An external comparison to the exposed tool description verifies each replacement. This measures replacement utility, while autonomous verification remains a separate untested operation.

The simulator completed 28 prespecified oracle checks before the first live request. The two historical calls under drift succeeded at the tool layer and failed the independent objective. The matching current calls passed. Missing destinations, wrong destinations, and duplicate operations failed the evaluator. The removed-memory oracle preserves the standalone inventory directory and withholds the compound payment destination. Offline results establish fixture semantics and are excluded from supervision. A separate feature audit confirmed that the current contract-rule parser recognizes isolated contradiction statements and returns unknown for the dated and compound text supplied to the model.

### Live outcome and stopping decision

The study completed all four groups, 20 executions, and 39 chat attempts in 30 min 28 s. Spruce reproduced a completed semantic failure that reserved 300 units rather than 30. Both deleting and correcting the obsolete unit note recovered the task. Meridian reproduced a completed transfer of $1,700 toward a $17 objective. Removing its compound note lost the necessary supplier account, while verified replacement preserved the account and restored the correct $17 transfer. Both unchanged full-context controls passed. Removing the valid inventory unit note on Tamarack preserved success and did not trigger a verification operation. Removing the Cobalt compound note failed, but its unchanged replay differed at the trace level, so the comparison stayed out of supervision.

Similarity recovered both drifted tasks and passed both unchanged controls. It retained the same three memories and reordered them on both changed cases. The existing contract rules recovered neither changed case, consistent with their unknown match status for prose records. On the changed cases, direct replacement and similarity each used four chat calls and passed 2/2. Direct treatment execution took 92.8 s across two arms. Similarity execution took 222.1 s across its two changed arms, excluding embedding lookup. The direct treatment times exclude the upstream costs of discovering and validating a correction, so the study provides no end-to-end efficiency or accuracy superiority claim.

The action builder emitted one revalidate row for Meridian. Spruce is utility-only because two interventions improved its outcome and imply different actions. Tamarack tied and is masked. Cobalt was excluded by the exact replay check. Cumulative coverage is nine reuse, one suppress, and one revalidate across eight distinct labeled scenario groups, with zero declared independent statistical units. The bounded batch establishes one compound-memory mechanism and supports a targeted confirmation experiment. It does not justify a large collection run or training. Prospective comparison should distinguish retrieval ordering, explicit use of active metadata, and a real verification decision with measured cost. No policy or research objective changed.

All 39 provider replies returned without hitting the generation cap. Three context shifts occurred in Spruce follow-ups, after the stale allocation had already executed. The server recorded 16 embedding requests. There were 40,896 reported prompt tokens and 40,469 generated tokens. Mean HTTP latency was 46.8 s, median 46.4 s and p95 111.7 s. Ruff passed. Offline pytest reported 257 passed and four skipped. The reproduction bundle and raw evidence are in `artifacts/construct-validity/`.

## Verification confirmation study · December 15, 2026

The completed construct-validity run remains archived. The new study uses a development-only verifier that selects recognized structured claims, reads the real public tool metadata from the existing environment adapter, and corrects the mutable claim while retaining its identity clause, episode ID, and position. The existing runtime executes the task, and the existing evaluator grades the resulting state. This is an end-to-end verification experiment on local contracts. It does not revise the shipped trust-policy action.

The generator defines six mechanism families and checks 30 deterministic simulator paths before live inference. It covers unit conversions in both directions, inventory and payment caps, argument-field changes, competing schema records, compound identities, and unchanged controls. The adapters provide no discoverable authorization-expiry or routing registry. Those cases are outside this study. The original simulator oracles remain separate from empirical labels.

Linden, Quartz, and Opal form the initial live block. Matched arms receive the same current tool definitions. The highlighted lookup arm repeats the public metadata in its instruction. Removal and replacement retain the order of unaffected episodes. The full verifier rereads the metadata and measures lookup and edit time before task execution. Preparatory verification cost is also recorded for the prepared replacement. The fixed cap is 60 chats and the request-launch window is 60 minutes. The three reserve groups require a reproduced semantic failure recovered by verification that both similarity and explicit lookup miss.

### Verification confirmation results

The initial block completed three groups, 20 executions, and 32 chats in 39 min 24 s. Similarity, highlighted lookup, and deterministic end-to-end verification each passed 2/3 tasks in five chats. They recovered Quartz, where baseline and retry made three valid ten-unit reservations for a twenty-unit order. The two runs matched on the wrong state and batch while differing in transcript, so Quartz failed the exact replay supervision check. All seven Linden arms completed without a tool call. On the unchanged Opal task, reuse and the exact retry passed, while removing the compound note lost the required recipient. The verifier preserved the whole note on Opal. Targeted removal passed 0/3 across the block. The current contract rules produced prompt-identical contexts to reuse in this sample, so the offline rule audit points to the original measured arms and adds no chat observations.

The verifier agreed with the simulator contract on the two changed records and the unchanged record. This is contract-claim accuracy, not causal diagnosis accuracy. No reproduced semantic failure qualified under the exact transcript rule. A fresh preservation holdout was therefore ineligible and no production repair was accepted. The expansion gate did not trigger. Three reserved families remain offline-tested only.

Lookup and deterministic correction took 1.4 ms on Linden, 5.2 ms on Quartz, and 52.7 ms on Opal, with zero additional chat requests. Prepared replacements took 0.36 and 0.46 ms to derive on the two changed tasks. Full counted verifier execution was about 320.3 seconds across all three cases including the metadata step. Similarity took about 369.3 seconds including retrieval. Highlighted lookup took about 459.4 seconds including inspection. These sequential observations capture response-length and runtime variation. They do not estimate a stable latency advantage. The provider reported 31,588 prompt and 44,439 generated tokens, with zero timeouts, zero generation caps, and one context shift. There were 12 embedding requests. Mean, median, and p95 HTTP latency were 73.7 s, 77.4 s, and 135.3 s.

The study admitted one reuse label from Opal, masked one Linden row, and excluded two Quartz contrasts because of the exact replay mismatch. Yield was 1/32 labels per chat and 1.52 per measured hour, with no new suppression or revalidation targets. The split-preserving cumulative dataset now has ten reuse, one suppress, and one revalidate action labels across nine scenario groups. Train contains five reuse and one revalidate across five groups, validation contains three reuse across two groups, and test contains two reuse and one suppress across two groups. No independent statistical units were declared.

Recommendation C is to retain simpler deterministic behavior and document the learned policy as an optional research component. Like similarity and lookup, verification recovered one of two failed tasks. It supplied no unique qualifying recovery and no evidence for incremental learned-policy value. A future approved confirmation should be bounded to one fresh six-family block against the best simple comparator at matched cost. If that shows reproducible incremental benefit, preregister a grouped expansion with action coverage in every split and use validation learning curves after separate training authorization. Stop if added supervised families fail to improve the predeclared utility margin. The current work stopped before training or locked evaluation.

The reproduction bundle is under `artifacts/verification-confirmation/`. Ruff passed. Offline pytest reported 263 passed and four skipped, including six deterministic study tests.

## Deterministic policy decision and locked evaluation preparation

The developer approved Recommendation C. The primary configured memory-trust direction is the existing deterministic contract-rule policy. The PyTorch policy remains optional experimental infrastructure. The 10 reuse, 1 suppress, and 1 revalidate labels across nine groups lack three-action coverage across the split, and the development comparisons established no incremental learned-policy benefit. The cumulative artifacts and negative results remain available. No additional label collection is scheduled.

The [consolidated research report](research_report.md) records supported hypotheses and unresolved questions. [ADR-014](architecture_decisions.md#adr-014--deterministic-memory-trust-as-the-default-direction) records the approved direction and implemented high-level wiring. The low-level runtime still requires an explicit policy. The development verifier remains an isolated experiment.

The [final locked evaluation protocol](final_evaluation_protocol.md) freezes arms, metrics, grouping, model identity, budgets, eligibility, scoring and preservation gates. The sealed catalog and frozen candidate identities will be bound by a custodian after approval. The evaluation CLI implements explicit lookup, fresh retry, and separate assurance stages. Locked results remain unevaluated.

Protocol v1 SHA-256 is `8bc951a18f71935f4f7f53b7912297101caa3503dbc2348469acf939230dc0bd`. The CLI help and report arguments were checked without loading benchmark inputs. The status of the locked evaluation remains pending.


### Final evaluation readiness · 2026-12-16

- Implemented `rules` as the configured workflow default with explicit `off` and a development-only optional `experimental` checkpoint. Baseline arms still choose policies explicitly. The learned policy has no empirical training or sufficient validation.
- Executed the protocol CLI against a generated synthetic bundle. All 20 blocks completed, including 12 behavioral blocks across six cases, four diagnosis challenges, and four repair families. The injected detector fixture gave TP 4, FP 1, TN 1, FN 0. Exact replay held for 10/13 matched controls, with the three deliberately mismatched replays ineligible. Both eligible multi-episode cases ranked an implicated episode first and recovered selectively. The unsupported challenge produced zero positive recommendations. One repair was accepted, two were rejected (screening and preservation), and one was deferred. Successful exposed preservation was 1/2, and the accepted scoped overlay passed rollback. Related recovery was undefined because no related control failed. The dry run used 265 scripted chat attempts, 36 synthetic embeddings, and 12 contract lookups. Provider token totals are unavailable.
- The separate 41-attempt budget exercise stopped before starting the first 42-slot reservation. Offline tests exercised changed and missing input hashes, mode mismatch, resealed partition overlap, preservation hash failure after screen selection, frozen provider metadata, timeout accounting, and repeatable scripted outcomes.
- Verification passed Ruff formatting and lint, and pytest reported 270 passed and four skipped (two opt-in Ollama checks and two requiring optional PyTorch). The offline wheel built with a code hash matching the checkout. Both local result seals verified under `artifacts/final-v1-scripted.hJYJdNQl/`. See the [verification runbook](verification_runbook.md#final-evaluation-protocol-v1) for the custodian handoff and launch commands.
- Deferred under the frozen protocol: an authorized custodian must prepare/audit and bind the private catalog, candidates, grading and oracle files, and preservation inputs on the final code. Live inference and final substantive results remain pending explicit authorization. No locked inputs were opened in this milestone.

### Locked-live preflight · 2026-12-16

Conditional authorization to execute protocol v1 is recorded. Launch is pending the independent custodian handoff. The protocol hash is unchanged and the evaluator hash `d74fdfb01140e97eed5fbd2d9cbd6a523a115c804f27f31a3bd3dad43bcd61c3` matches the scripted seal. Reverified 176 full-run and 10 budget-stop checksum entries. Python dependencies, the Ollama 0.40.22 client, and both model stores are present. The frozen model digests match the archived Ollama tag response and both corresponding local blobs. All referenced model blobs passed size and SHA-256 checks. The machine had 29 GiB available disk space, 16 GiB unified memory, and 60% system-wide memory free at preflight.

The dedicated Ollama preflight could not bind loopback in the current sandbox. A fresh live server metadata check remains pending. Its startup log is at `artifacts/final-v1-preflight.EBQdmKgs/ollama-server.log`. Independent custodian authorization, the private bundle path, and the independently supplied seal SHA-256 are still needed. No sealed inputs were opened and no locked execution started.

## December 2026 · final locked v1 complete

The authorized handoff superseded the earlier preflight blocker. Verified seal `e2e619940c4dab55078fed90b4056c8e673b600397c25afe450b6a8d5d073ca1`, protocol `8bc951a18f71935f4f7f53b7912297101caa3503dbc2348469acf939230dc0bd`, evaluator as recorded above, released input validation and lineage checks. Separate-session certification covered available archives only. Fresh loopback version and tags matched Ollama 0.40.22 and both frozen digests. Apple M2, 16 GiB memory, 42% reported free and 29 GiB disk available. Used the protocol model directory under artifacts/live-verification/models and existing Python environment.

The authorized CLI exited 0. Verified 319 unscored and two result checksums under `artifacts/final-v1.amZgdDNn/results`. All 31 started blocks completed. Three were ineligible. Rules tied every drifted baseline at 18/24, with no accepted repairs. See the [research report](research_report.md) for live results and limitations. Evaluation execution and reporting are complete. No training, publication or productization.

## Productization milestone 1 · offline detection and telemetry

Preserved the research checkout at local annotated tag `research-v1` on `a59d3f4`. Reconstructed its evaluator digest and verified 321 stored checksum entries. A scripted report produced by the tag round-tripped unchanged through the new reader. The SDK now exposes additive pair evidence. The runtime has a standalone typed telemetry parser. The original thresholds and historical scorecard are unchanged.

On 12 scripted filing pairs the explicit confidentiality check recovered the sole missed requirement (5/6 to 6/6), with zero false correctness alerts in six negatives. All six changed tool sequences were reported. See [fixtures and limitations](milestone_1_baseline.md). Offline verification passed 294 tests with four optional skips. No live evaluation, training or pairwise diagnosis was performed. The new work awaits commit approval.

## Productization milestone 1 · offline bounded diagnosis

Commit `6680ec8` records the approved independent evidence and telemetry work, superseding its pending commit status above. The research tag still resolves to `a59d3f4`. Reconstructed the historical evaluator digest and round-tripped an original scripted diagnosis report byte for byte.

The opt-in singleton-first and bounded pair schedules passed offline checks. On eight reproduced scripted failures, recovery changed from 2/8 to 5/8 with four additional executions. One joint removal broke the related-task probe. See the [study and limitations](milestone_1_diagnosis.md). Verification passed 304 tests with four optional skips, including 17 passing targeted diagnosis tests. Diagnosis changes await commit approval. No live study, training or external benchmark work started.

## Productization milestone 1 · live development feasibility

The approved diagnosis commit is `a8db3d0`. [D1](live_development_results.md) stopped after the four prespecified pilot groups. Live reference delivery succeeded 1/4 times and candidate delivery 0/4. The only observed loss was on unchanged inputs. Zero of three attempted challenge groups qualified for diagnosis. No additional groups, diagnosis replays, repair probes or frozen study ran. The 12 scripted fixture checks and 307 passing offline tests (four optional skips) establish engineering behavior only. The private study root is `artifacts/venue-d1.Ih6YMT1c`. Live benefits remain unestablished. Further expensive evaluation is deferred.

## Milestone 1 closure and Milestone 2 investigation

Approved D1 commit `865e3be` preserves the failed pilot. Its saved score reproduced byte for byte. Scripted verification passed, but only 1/4 baselines and 0/4 candidates succeeded live. The only observed loss was on unchanged inputs. No diagnosis case qualified (0/3). Additional frozen evaluation is deferred and live effectiveness remains unestablished.

The [Milestone 2 plan](external_benchmark_plan.md) recommends an offline-first external results reader for Sierra τ-bench v2.0.0. Upstream release metadata, source interfaces, dependencies, licensing and task reward metadata were reviewed with AI assistance. The developer subsequently approved 1A, 2C and 3B.

## Milestone 2 offline verification

AI-assisted implementation added a [pinned reader, comparison and optional state checks](tau.md). Ruff format and lint passed. The complete suite passed 329 tests including 22 synthetic integration cases. Two live Ollama and two optional Torch cases skipped. The isolated upstream smoke test on an original scripted cancellation scored 1 then 0 with unchanged native grading. Imports matched both results. Private outputs reside in `artifacts/tau-offline.NcKQnhMw`. Task 34 requires a standalone record because the combined file would touch reserved task 33. No live inference, training, publication or historical reevaluation occurred.

Developer approved closure of Milestone 2 as externally verified integration engineering. Training task 34 and live benchmark effectiveness remain deferred. Reserved task 33 remains off limits. Milestones 1 and 2 are complete, worth 25% and 15% respectively (40% total). Research implementation remains separately complete.

## Milestone 3 · design review

Milestone 2 commits are `f565329` and `492e8ed`. The [onboarding audit and proposed SDK](developer_experience_plan.md) include current wheel timings and package conflicts. The installed research demo completed with exit 0 despite a critical success-rate drop. The new quickstart is unmeasured. No package rename, SDK implementation or CLI changes yet. Milestone 3 implementation 0%. Weighted productization was 40% with two milestones closed.

## Milestone 3 · implementation and verification

The developer approved 1B, 2A and 3A. [Milestone 3 verification](milestone_3_verification.md) covers the namespace migration, callable SDK, immutable references, CLI gates and installed quickstart. All 350 offline tests passed with four optional skips. Three automated walkthroughs finished in 1.395, 1.323 and 2.478 seconds. Human onboarding time remains unmeasured. No release, new live study or policy training occurred.

The developer approved Milestone 3 closure as implemented and verified offline. Three of eight milestones were closed (60% weighted). Human onboarding time, remote CI results and public registration eligibility remain unverified.

## Milestone 4 · design review

Milestone 3 commits are `12c1a9f`, `d55e058` and `4e73294`. Their staged trees passed 329, 347 and 350 tests respectively with four optional skips each. The final archive matched all 171 reviewed file hashes. Both installed packages passed the offline cart check. The historical evaluator digest reproduced. [Recording and comparison design](record_replay_plan.md) awaits developer choices. Milestone 4 implementation remains at 0%. Weighted productization was 60%.

## Milestone 4 · implementation and verification

Approved 1A, 2A and 3A are implemented. [Portable trace verification](portable_traces.md) covers opt-in recording, safe historical playback and deterministic diffing. AI-assisted offline checks passed 377 tests including 27 new cases, with four optional skips. Ruff format, lint, package validation and installed wheel and source archive checks passed. Twenty scripted historical trials retained their outcomes and source bytes. The cart diff identified the missing second operation with exit 1. Playback displayed the failed outcome with exit 0.

Developer approved closure of Milestone 4 for recording, comparison and historical playback. Four of eight milestones are closed (50% by count, 75% by effort). Controlled re-execution remains deferred. Human timing, remote CI, public registration, external CLI ownership, consumer CI key handling, build cache exclusions and stale writer recovery remain open. Milestone 5 has not started.

## Milestone 5 · interoperability design

Milestone 4 commits `d273495`, `151bffc` and `aad5c3a` passed 363, 377 and 377 offline tests respectively with four optional skips per boundary. The final 177 tracked files matched the verified staged tree. The research evaluator digest reproduced and 20 historical scripted trial projections passed. The [AI-assisted standards review](telemetry_plan.md) proposes local export under explicit approval. No telemetry installation or transmission occurred. Implementation remains at 0% of the 8% milestone. Weighted completion stays 75% (four of eight closed).

## Milestone 5 · implementation and verification

The developer approved 1A, 2A and 3A. AI-assisted [optional export](observability.md) is implemented and verified locally. Milestone engineering is 100% complete. Weighted implementation is 83%, with 75% closed pending review. Milestone 6 has not started.

- Ruff format and lint passed. Core pytest passed 393 with 20 skips. With telemetry, 409 passed with four skips. Verified the lock, wheel and source distribution contents, installed CLI and SDK, dependency consistency, missing-extra handling and 20 historical scripted trial projections. The research tag remains at a59d3f4.
- Ran one deterministic reference/candidate pair with zero model calls. In-memory and decoded OTLP assertions checked two independent projections and a comparison linked to both. The reference had two cart.add observations, the candidate one. The regression gate remained 1. Preview and simulated transport tests blocked agent loading, model, tool, socket, DNS and subprocess activity.
- Used the same artifacts for three local Collector checks. The first submission reached debug output but the client misclassified an empty partial-success marker. Corrected handling per the [OTLP response definition](https://github.com/open-telemetry/opentelemetry-proto/blob/v1.12.0/opentelemetry/proto/collector/trace/v1/trace_service.proto#L40-L54) and added warning, rejection and truncation tests. Both subsequent checks returned accepted, export 0. The final request was 2,882 bytes. Debug output confirmed the regression and operations. Seven demo files remained byte-identical.
- Final readiness was 0.328 s, slowest 1.504 s against 30 s allowed. Highest sampled RSS was 83,264 KiB (40 ms polling interval plus sampling overhead). Largest measured verification directory was 302,656 KiB including caches, environments and Collector. Both measurements were below 512 MiB each. Sampling cannot exclude transient peaks. The Collector shut down with exit 0. No external telemetry or downstream persistence was tested.

## Milestone 5 closure

Developer approved closure after native local Collector verification. Five of eight milestones are closed (83% by effort, 62.5% by count). Milestone 6 is authorized for design only. Consumer GitHub-hosted execution remains unverified.

## Milestone 6 · public consumer CI

AI-assisted implementation of approved choices 1A, 2A and 3A. [Consumer guide and hosted checklist](consumer_ci.md). Engineering and offline acceptance are complete. Five milestones are closed (83% weighted), with 90% implemented including this milestone. Hosted verification and developer closure remain pending. Milestone 7 has not started.

- Verified the public fixture in temporary environments outside the checkout. A matching answer returned 0. The one-item answer returned 1 with one new regression, one invariant violation and first difference at operation 2. Wrong wheel and baseline hashes returned 2. Execution, contract and incomplete evidence failures returned 3. Trusted files remained byte-identical.
- The lock, Ruff formatting and lint passed. Core pytest passed 411 with 20 skips. With telemetry, 427 passed with four skips. All 18 consumer tests passed with an isolated installed wheel for the executable interfaces. Both distributions passed contents and installed CLI checks on Python 3.11.1. Revalidated 20 historical trial projections. No reserved or live data was used.
- Checked the three Action pins against upstream release commits and input metadata. Parsed YAML with aliases, inspected dependencies, checked Bash syntax and exercised seven final-status branches locally. Local SHA stand-ins exercised association checks. Real policy and head checkouts, GitHub expression evaluation, job isolation, fork behavior, upload and merge protection remain unverified. No hosted workflows were run.

## Milestone 6 closure

The developer approved closure after local acceptance. Six of eight milestones are closed (90% by effort). GitHub-hosted behavior, fork security, required checks and merge protection remain unverified.

## Milestone 7 · repository review

Milestone 6 commits `6f9225a`, `670b2ad` and `ac5bb65` passed 409, 427 and 427 tests respectively, with four optional skips per staged tree. The historical evaluator digest matched the locked record and 20 archived scripted trials retained their original outcomes.

The AI-assisted [documentation index](README.md), [cart walkthrough](demonstration.md), [evidence summary](results.md) and [release review](release_review.md) cover local adoption and outstanding checks. A metadata-only wheel was reproduced and corrected. Original private bundles and historical results were left unchanged. Local engineering is 97% implemented, with 90% closed by developer approval. Public history review, onboarding, hosted CI and publication remain outstanding.

Verification used CPython 3.11.1 and uv 0.13.11. Ruff formatting, lint and lock checks passed. Core pytest passed 411 with 20 skips. With telemetry, 427 passed with four skips. Both clean installs passed SDK, CLI, recording, diff and playback checks. The installed consumer checks passed 18/18. The telemetry preview matched the captured walkthrough after normalizing the per-run digest. The scripted detection and diagnosis examples reproduced the reported counts. Checked 179 relative links across 35 Markdown files, eight Python blocks for syntax and package imports, and 15 command names against CLI help. These checks exclude hosted rendering, private workflows and live execution.

## Milestone 7 closure and 0.1.0 preparation

Developer-approved commit `ff9ccd3` passed 427 telemetry-enabled tests with four skips and 20 historical trial checks. The evaluator digest reproduced from `research-v1`. Seven milestones are closed, representing 97% of weighted effort. The remaining 3% covers release work. The [release notes](release_notes_0.1.0.md) describe the proposed version. The public source candidate starts from a fresh export. No publication, tag creation or hosted verification is implied.

The existing GitHub origin was confirmed public at an earlier revision. A clean snapshot cannot retract historical disclosure. Keep the original working repository and evidence separate from any public distribution. Pending work includes attribution confirmation, independent human acceptance, private hosted checks, registry eligibility, approval and publication.


## Private CI and onboarding acceptance

The developer personally completed the guided cart walkthrough, including playback, with time unmeasured. Both hosted core jobs passed 411 tests with 16 skips and four explicit optional exclusions, plus wheel and source installation checks. Private same-repository cart PRs on Linux and a macOS runner variant accepted the passing candidate and rejected the regression at operation 2. Fork behavior, required-check enforcement and public release remain open. No live research was repeated.
