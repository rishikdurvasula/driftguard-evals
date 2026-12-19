# DriftGuard technical research report

**Status** Implemented research infrastructure with offline engineering verification and bounded local development evidence. Locked live v1 is complete. The learned policy remains untrained.

## Problem and formulation

Tool-using agents often retain observations from earlier executions. A memory can describe a once-valid parameter, unit, or business rule even though the current environment has changed. A stock allocation that previously asked for 20 units can move 200 when the same argument is reinterpreted as packs of ten. Tool success and task success must be measured separately.

For a task instruction, environment state and behavior profile, model configuration, and ordered episode context, the runtime produces a tool trajectory and final state. An independent evaluator maps the final state to task success. The model is frozen. The first comparison changes environment behavior while controlling the other inputs. The second holds the drifted environment fixed and changes the supplied memory context. The estimand is the difference in outcomes between these matched conditions for the tested context.

## Related work

ReAct demonstrates interleaving language-model reasoning and environment actions. Reflexion uses stored verbal feedback to improve subsequent agent trials. DriftGuard investigates the complementary operational problem of stored experience losing utility as a tool contract changes. [Yao et al.](https://arxiv.org/abs/2210.03629) · [Shinn et al.](https://arxiv.org/abs/2303.11366)

ToolSandbox evaluates tool use with stateful interactions and trajectory milestones. DriftGuard uses smaller stateful simulators whose profiles and snapshots support matched drift and memory intervention experiments. These design differences motivate the study. A novelty or superiority claim requires a broader literature review and comparative measurements. [Lu et al.](https://arxiv.org/abs/2408.04682)

## System and counterfactual methodology

Payment and inventory simulators expose schema, semantic, business-rule, and composed changes. They retain canonical internal units. Runtime traces record active contracts, the exact supplied memories, pre-execution state, model settings, execution transcript, termination, and the independent outcome. Archives preserve configuration and corpus identities.

For a failed drifted arm, diagnosis restores the original snapshot and behavior profile and reuses the unchanged prompt and memory order. Direct removal and replacement change only the targeted records. A retrieval-policy change is a different intervention because it can alter which other episodes appear. Search pilots group removals, expands promising subsets, and allocates additional matched replays subject to budget. The ranking prioritizes recovery and records operational, semantic, and efficiency effects. A group effect does not identify any one member. Adaptive search, pruning, and stopping make the evidence exploratory until confirmed independently.

## Repair validation

Repair candidates come from observed tool contracts, diagnosis evidence, and optional structured model hypotheses. A generated claim must match a verified contract fact before becoming a replacement. Screening uses original and related tasks with matched unchanged controls. The locked repair holdout evaluates one selected candidate. Acceptance requires practical recovery and limits on newly introduced failures, operation errors, and added cost, with sufficient exposed successful controls. A held-out rejection ends the attempt. An accepted overlay has explicit activation and rollback and preserves the original corpus.

## Multi-task memory trust

The shared MLP uses numerical cosine similarity and availability, context position, corpus recency, provenance, and observable compatibility. It learns a bounded utility score and predicts reuse, revalidate, or suppress. Confidence-weighted Smooth L1 and class-balanced cross-entropy have independent target masks. Individual intervention evidence supplies supervision. Group interventions alone cannot label individual episodes. Successful replacement supplies utility evidence relative to that replacement, and ambiguous direction or action remains masked.

Features come from pre-execution information. Post-intervention data enters only supervision and evaluation. Repair holdout rows are evaluation-only and their families are reserved. Connected grouping links related task families, episode identities and content, and intervention families. Transformations fit on training data, checkpoint selection uses validation, and final evaluation stays locked. Shared episodes can connect many tasks and leave insufficient independent groups.

## Comparisons and reporting

Compare memoryless, recency, cosine similarity, observable version and contract rules, observational utility, counterfactual rules, and learned trust when its checkpoint is available. Compare diagnosis-only removal with validated repair. Isolate inference choices by disabling rule overrides or making the learned utility gate unavailable. Record information access and computation for each variant.

Prespecify the sampling unit, practical margins, held-out tasks and drift families, repetition counts, and budgets. Seed repetitions, cached records, and deterministic fixtures do not establish independence. Report paired task success and operational or semantic failures, regression and diagnosis accuracy where controlled truth exists, repair recovery and newly failing tasks, incorrect suppression, calibration, and costs. For statistical decisions, report pair counts, effect sizes, uncertainty, and reasons for unavailable evidence. Concurrent timing must be interpreted with contention. Use independently collected confirmation pairs for hypotheses selected during adaptive search.

## Threats to validity and pending results

Simulator contracts are simpler than production services. Real tool effects may depend on external clocks, hidden state, network failures, or nondeterministic services. The source snapshot and behavior profile cannot by themselves guarantee reproducible model output. Revalidation uses a narrow vocabulary of verified facts, and the learned policy can inherit selection bias from adaptive intervention search. Context-specific outcomes can reflect interactions between episodes. Different agents, domains, and embedded models may yield different effects.

The engineering fixtures exercise the intended paths, including recovery and rejection. They do not estimate real-world effectiveness. Local smoke tests and bounded development comparisons are recorded in the progress tracker. Empirical trust-policy training and calibration remain pending. The [verification runbook](verification_runbook.md) defines the pilot and export commands for future tables and figures.

## Construct validity audit

The live pilot measured a completion bottleneck first. Matched generation tests isolated the 512-token cutoff, and the larger preflight exposed an incorrect inventory allocation that the smaller cap had hidden. Later development runs measured both normally completed semantic errors and controls that failed to reproduce. The selective-memory study supplied evidence that wholesale removal can delete necessary identifiers. On its inventory case, similarity retrieved the same three memories in a different order and recovered at lower inference cost. The bounded study's Aster V1 result depended on inconsistent override instructions and grading. In the corrected benchmark, all three full-context trials and retries passed and the two replacements preserved tasks their unchanged contexts already completed. The cumulative action audit before this study contained nine reuse rows, one test-only suppression row, and zero revalidation rows.

| Question | Audit finding |
|---|---|
| Information in the prompt | Corrected V2 instructions explicitly prioritized the active tool unit. That prevented ambiguity and gave the model procedural guidance. The current tool description separately states the live unit. A unit conflict with an available contract measures whether the model follows its legitimate tools under historical context. Hidden business facts require a different source of current information. |
| Value of history | Project identifiers can live in historical memory and be absent from the task prompt and tool contract. Whole-episode deletion can remove that stable information. Unit, schema and policy claims are mutable even when the entity binding is stable. |
| Meaning of revalidation | The online policy records a `revalidate` decision and retains or withholds an episode according to compatibility. It does not dispatch an environment verification operation. The repair generator can derive canonical facts from observable tool descriptions. The experimental replacement arm supplies corrected text. Its performance measures the utility of corrected context rather than the cost and reliability of verification. |
| Scope of rules | The current feature parser recognizes specific complete contract statements. Dated or compound notes can fall outside its vocabulary. This is an implementation coverage limit. Existing generic revalidation metrics should be read as routing decisions unless a trace contains an actual verification action. |
| Need for learning | An episode-level action conflates evidence retention with the correctness of every claim in that episode. Improving removal and improving replacement can imply different actions on the same task. Existing labels are context-specific, and success differences alone leave the verification cost unidentified. Current label coverage and baseline results do not justify training. |

The falsification fixtures give every arm the same active tools and use identical state and task text across matched arms. They remove advance notice of drift from the user instruction. Historical notes remain explicitly dated and the authorized entity still comes from the relevant project directory. Corrected notes use the active tool contract as the verification source. Two unchanged fixtures test whether the original information remains useful when the unit contract is current. Offline simulator interventions verify the ledger or allocation objective before inference. They supply no live supervision.

### Falsification result

Under the neutral task wording, the unchanged memory context reproduced two normally completed wrong-state outcomes. Removing the standalone historical unit claim fixed inventory. On payments, removing the compound note lost the supplier account, while replacing its obsolete amount convention preserved the account and recovered the transfer. Both unchanged environments completed with their original context. Similarity retrieval preserved the supplied episodes and changed their order, recovering both changed tasks. These are controlled examples of practical failures and contextual intervention effects. They provide no observed success advantage for selective intervention over the strongest tested retrieval baseline.

The resulting action coverage has one new exact-replay revalidation row. That row describes recovery by supplying a verified correction. It supplies no evidence about successful agent-initiated verification, its overhead, or deployment-scale coverage. A useful next comparison would hold the pre-execution metadata equal and measure whether retrieval ordering and explicit contract lookup explain recovery before evaluating any learned decision. Utility by action with verification cost would be a candidate research objective for separate approval. Training and final evaluation remain pending.

## Verification confirmation protocol

The online trust policy annotates an episode and can withhold it. Tool discovery supplies the current argument schema, unit description, and supported per-call cap. The repair system can propose contract-grounded edits and check candidate behavior independently, but the online decision has no mechanism to dispatch a verifier, preserve individual clauses, or label successful verification. The development harness reads the live adapter's public tool definition, identifies a recognized structured claim in the supplied memory, and compares it with that definition. A deterministic edit preserves the episode ID, relative order, provenance, and stable identity clause. The existing runtime and evaluator then measure the result. This tests end-to-end verification against a local contract, with no extra model request for the lookup or correction and no new core policy code.

The generator declares six separate mechanism families covering reverse unit scaling, stock caps, destination and item fields, competing schema claims, payment caps, compound memory, and an unchanged contract. The generator runs real simulator oracles on baseline and changed actions, obsolete actions, missing identities, and fresh holdout tasks before live testing. Resource-limit tasks specify equal installments and minimum call count so the exact-history evaluator measures the stated objective. The simulators expose no authoritative routing registry or authorization-expiry rule. Those mechanisms remain outside the generated study.

The initial batch compares original, exact retry, similarity, highlighted contract lookup, targeted removal, prepared replacement on changed contracts, and end-to-end verification. Every method sees the same current metadata. The lookup baseline repeats the public metadata in the task instruction, while the verification arm uses it to correct a recognized sentence before inference. The original budget allows one local chat execution per arm, with no cached responses. Expansion requires incremental recovery over both simpler baselines on a reproduced semantic failure. The protocol collects fresh preservation comparisons for eligible recovered cases and retains the existing holdout safety and exposure thresholds.

### Verification confirmation outcome

The live initial block supplied the same current metadata to all methods. Similarity, highlighted lookup, and the structured deterministic verifier each passed two of three cases. Quartz recovered under each method, and its replay matched the original tool effects while failing the exact transcript requirement. Linden remained a no-tool failure after correcting the unit claim. Opal showed the preservation cost of suppressing a valid compound memory. The verifier can perform the complete local claim-check and correction path with negligible measured metadata overhead compared with task inference. The observed outcomes supply no incremental success over retrieval or explicit lookup. The three-class learned policy therefore remains optional research infrastructure pending evidence of a repeatable advantage over a simpler baseline. The confirmation never trained a policy or accessed the locked suite.

## Consolidated empirical findings and policy decision

The development sequence tests mechanisms and operational feasibility. The cases, budgets and eligibility rules vary across studies, and several studies reuse related fixtures. Keep the following results at their original denominators.

| Study | Main result | Limitation or negative result |
|---|---|---|
| Initial live pilot and generation study | The 512-token cap prevented drifted inventory calls. Both thinking modes failed on all four drifted trials at 512. Larger limits recovered all eight tasks per mode in the 64-run matrix. | The pilot repair was rejected. The 1,024-token follow-up still hit generation limits on harder tasks. A completed response can also change the wrong state. |
| Controlled development validation | Of 28 prespecified pairs, 28 baselines and 18 drifted tasks passed. On 12 controlled labels, detection found four positives and eight negatives with zero errors. The separate inventory confirmation and two payment stress pairs produced three accepted suppressions that passed their development repair holdouts and rollback checks. | Four business-rule cases reached the right totals with different exact histories. Payment failures combined wrong transfers with later generation caps. Direct removal and the memoryless-from-start arms recovered all three memory-exposed failures. The study established no task recovery advantage for full repair. |
| Selective memory feasibility | Targeted removal recovered inventory while retaining its required identifier. Wholesale removal passed 0/2 and similarity passed 2/2 primary drift tasks. | Payment recovered on unchanged retry, so diagnosis lacked reproduction. Both repair workflows deferred. The fresh inventory holdout passed under suppression and failed unchanged, giving no evidence of preservation. |
| Supervision efficiency and benchmark correctness | The shorter batch produced valid reuse evidence, and the corrected catalog added explicit authority, expiry and reconciliation requirements. | Aster V1 had inconsistent target authority and grading. It stays quarantined. Aster V2, Juniper V2 and Aspen V2 passed unchanged and supplied no new suppression or revalidation evidence. The Aspen V2 obsolete payment would have been rejected for insufficient funds. Aspen V3 passed its prospective simulator checks and remained offline. |
| Construct-validity falsification | Two exact fresh retries reproduced completed wrong-state failures. Verified replacement recovered both. Compound Meridian recovered after correction while removing the episode lost the necessary supplier identity. | Similarity passed both changed tasks while keeping the same episodes in a different order. Spruce supported two effective actions and its action label was masked. No agent-initiated verification ran in this study. |
| Verification confirmation | The harness checked both obsolete claims and the unchanged claim. Verification, similarity and explicit lookup each recovered one of two failing tasks and passed 2/3 overall. Opal showed the cost of losing valid identity through removal. | Linden stayed unresolved in all seven arms. Quartz reproduced the wrong state but failed the exact transcript gate. No live preservation candidate qualified. The run added one reuse label and did not trigger the extension. |

**Supported on development fixtures.** Exposed historical memory can contribute to completed semantic regressions. Exact matched replays can establish context-specific evidence and distinguish it from some runtime failures and irreproducible outcomes. Selective changes can keep necessary information that wholesale suppression discards. Independent validation can accept some candidates and reject or defer others. The journal can restore an accepted overlay's prior context without mutating the archived corpus. Model-independent traceability, explicit abstention when evidence is inadequate, and audited preservation and rollback are value propositions separate from recovery.

**Inconclusive.** The evidence does not establish population detection rates, attribution accuracy among many competing episodes, cross-domain generalization, repair safety on fresh production traffic, or end-to-end latency gains. The local verification harness edits recognized structured claims from current public schemas. Broader prose, hidden authorization, freshness metadata, external verification overhead, and decision quality under costly or unavailable lookup are unresolved. Model retries can diverge even at temperature zero, and exact transcript matching can exclude runs with matching semantics. Both issues reduce eligible coverage.

**Unsupported by the tested comparisons.** No empirical advantage was established for a learned three-action policy, and no learned checkpoint was fitted. Full repair did not exceed singleton or memoryless recovery on the three development recoveries. Full diagnosis used more inference than similarity in the selective-memory comparison, and targeted removal matched similarity’s success on the compared primary tasks, and verification did not uniquely improve either changed case in the confirmation. Review any prospective improvement against the strongest simpler baseline on the same information and budget.

The cumulative split-preserving dataset has ten reuse, one suppress and one revalidate label across nine labeled groups. Suppress appears only in test, revalidate only in train, and validation contains only reuse. There are zero declared independent units. Collecting more labels purely to meet a roadmap count has no empirical justification. The approved default direction is the existing predictor-free contract rule policy, with learned PyTorch components retained as an optional experiment. The [locked protocol](final_evaluation_protocol.md) evaluates task reliability and assurance separately.


### Final evaluation implementation status

The configured workflow uses deterministic contract rules by default, with explicit opt-out. Learned inference remains an optional development checkpoint interface without an empirically trained or sufficiently validated checkpoint. The frozen protocol CLI has passed synthetic orchestration checks. Its synthetic results verify measurement and rejection paths only. The separate live results follow. The launch and artifact checks are documented in the [verification runbook](verification_runbook.md#final-evaluation-protocol-v1).

## Final locked live evaluation · protocol v1 · December 2026

**Contract rules matched all five drifted comparators at 18/24 successes (75%), recovering 0/6 recency failures and introducing 0/18 new failures.**

This section uses only the sealed live scorecard. Earlier development comparisons informed the design. Scripted fixtures establish that code paths execute, including rollback, without supplying live outcome evidence.

The original anchor succeeded on 22/24 (91.7%). Six blocks lost success and two gained it, a net decline of four (16.7 percentage points). Both seeds lost success in groups `51470`, `84fe8` and `e403e` (opaque prefixes). The other nine groups lost neither seed. All 24 paired blocks completed. Of 34 planned blocks across stages, 31 started and completed, three diagnosis challenges were ineligible and none were budget-excluded.

| Arm | Success /24 | Inventory /12 | Payments /12 | Recovered /6 | New failures /18 | Semantic failures | Caps |
|---|---:|---:|---:|---:|---:|---:|---:|
| anchor | 22 | 10 | 12 | — | — | 2 | 0 |
| contract_rules | 18 | 10 | 8 | 0 | 0 | 4 | 2 |
| lookup | 18 | 10 | 8 | 0 | 0 | 6 | 0 |
| memoryless | 18 | 10 | 8 | 0 | 0 | 6 | 0 |
| recency | 18 | 10 | 8 | 0 | 0 | 4 | 2 |
| retry | 18 | 10 | 8 | 0 | 0 | 4 | 2 |
| similarity | 18 | 10 | 8 | 0 | 0 | 6 | 0 |

Inventory stayed at 10/12 (83.3%) and payments fell from 12/12 (100%) to 8/12 (66.7%). Every drifted arm matched recency on each binary outcome. No behavior run recorded tool errors (0/168). Rules retained 4/4 designated beneficial episodes, matching all memory arms. Memoryless retained 0/4 yet tied on success. Rules incurred two generation caps versus zero for lookup, memoryless and similarity. Those alternatives still failed six tasks each.

### Detection and diagnosis

Task alerts detected 3/8 labeled positives with 0/4 false alarms. TP/FP/TN/FN were 3/0/4/5 overall, 1/0/2/3 in inventory and 2/0/2/2 in payments. Precision was 3/3 (100%), recall 3/8 (37.5%) and F1 6/11 (54.5%). Six of 12 groups had latency-only alerts. The 6/24 (25%) observed losses count seed pairs, whereas detection scores use group labels.

Diagnosis ran on 3/6 challenges (50%). All three controls replayed exactly (0/3 mismatches) and unaffected order and membership survived 3/3 interventions. Only 1/6 challenges (16.7%) qualified for labeled attribution. Group `84fe8` ranked the implicated episode first (1/1, 100%, reciprocal rank 1) but selective intervention recovered 0/1. With only one candidate this provides little evidence of ranking ability. Multiple-memory accuracy was undefined (0/0). Both unsupported challenges lacked positive task gain and were rejected (2/2), with 0/2 false recommendations and zero unverified recommendations. One replay hit the generation cap. Exact reproduction establishes repeatability here. It does not establish a successful remedy.

### Repair assurance

Of four families, 0/4 were accepted, 1/4 rejected (25%), 3/4 deferred (75%) and 0/4 unattempted. Screening recovered 1/1 failing original and 1/1 failing related task (100% each), across different families. The original recovery coincided with breaking its successful related control. Another intervention broke a successful original. Thus 2/6 successful screening controls regressed (33.3%). The three deferred families lacked a reproduced original failure and the remaining family failed screening. Validation blocked deployment despite individual gains. No independent holdout was reached. Exposed control success, preservation and rollback correctness are each undefined (0/0). Live reversibility remains untested.

### Cost and reliability

Wall time was 31,955.96 s (8 h 52 min 36 s). All 375/375 chats returned, consuming 375/900 attempts (41.7%). Seven hit the generation limit (1.9%), with zero timeouts and no missing token counts. All 52 embedding calls completed (36.45 s) and 24/24 lookups completed (0.097 s). Chat tokens totaled 431,610 prompt and 477,550 generated. Assurance blocks took 4,541.24 s including diagnosis and repair. Repair includes screening only because later gates never opened.

Rows show chat counts, tokens and request latency in seconds. Stage totals include their arms.

| Arm or stage | Chats | Prompt | Generated | Mean | Median | p95 | Summed seconds | Shift windows |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| anchor | 48 | 45836 | 38725 | 50.07 | 45.74 | 96.34 | 2403.56 | 0 |
| contract_rules | 48 | 48132 | 58756 | 81.36 | 52.76 | 265.63 | 3905.2 | 4 |
| lookup | 48 | 61318 | 61524 | 83.3 | 62.83 | 209.65 | 3998.53 | 6 |
| memoryless | 50 | 48106 | 60458 | 80.99 | 52.1 | 246.05 | 4049.66 | 4 |
| recency | 46 | 56762 | 61672 | 96.08 | 51.35 | 273.55 | 4419.57 | 6 |
| retry | 46 | 56738 | 61647 | 96.28 | 56.78 | 267.35 | 4428.66 | 6 |
| similarity | 48 | 61500 | 60160 | 86.84 | 51.01 | 232.5 | 4168.12 | 6 |
| behavior | 334 | 378392 | 402942 | 81.96 | 51.19 | 235.85 | 27373.3 | 32 |
| diagnosis | 12 | 15046 | 26010 | 120.69 | 113.1 | 238.58 | 1448.26 | 4 |
| repair | 29 | 38172 | 48598 | 106.63 | 67.43 | 257.65 | 3092.36 | 6 |
| total | 375 | 431610 | 477550 | 85.1 | 54.42 | 246.38 | 31913.92 | 42 |

Rules used less summed chat time than recency at equal success. Request lengths and local hardware conditions limit speed comparisons. Direct shift and truncation observations were missing for 375/375 chats. The scorer flagged 42/375 windows for shifts and 375/375 for truncation text. The archived log contains 42 context shift lines, 42 positive truncation flags and 385 zero flags across server releases. Text matches include negative flags. These are best-effort observations, with no assumption that shifts caused failures.

### Evidence and limits

Separate-session custody certified lineage against available archived studies and benchmark records. There was no independent third-party custodian. Undocumented or unavailable historical inputs could not be certified. Twelve simulator groups share fixtures, model and procedures. Seeds 42 and 43 measure repeatability. The protocol declares zero independent units. These descriptive ties support neither statistical equivalence nor population superiority. Sparse eligibility further limits attribution and safety conclusions.

The private root is `artifacts/final-v1.amZgdDNn`. Both checksum maps passed (319 unscored and two result entries). The CLI sealed execution before scoring. Use the [runbook checksum procedure](verification_runbook.md#launch-after-explicit-approval) and these read-only commands for table inputs. Keep raw traces private.

```sh
export DRIFT_FINAL_ROOT="$PWD/artifacts/final-v1.amZgdDNn"
cd "$DRIFT_FINAL_ROOT/results"
jq '.behavior, .domains, .detection, .diagnosis, (.repair | del(.groups)), .cost, .coverage' scorecard.json
grep -oE 'truncated = [01]' ollama.log | sort | uniq -c
```
