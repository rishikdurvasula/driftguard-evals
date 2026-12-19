# Architecture

Start with the [system diagram](../README.md#architecture). External agents use [callable suites](#callable-suites). The controlled runtime below is needed for counterfactual experiments.

## Controlled runtime

A manifest resolves registered model, embedder, and environment adapters. The runner freezes an input corpus, clones it for each trial arm, creates a fresh environment, and invokes the bounded agent runtime. The evaluator receives a task's grading target and the final state. The agent receives the task instruction, active tool contracts, selected memory content, and tool feedback.

## State, memory, and traces

Payment ledgers use integer cents, and inventory uses integral stock units. Behavior profiles change external units, fields, or restrictions. A managed snapshot carries the environment type, schema and behavior versions, and a canonical JSON state fingerprint. Exact behavior matching protects replay from accidentally interpreting identical state under different semantics.

SQLite stores episodic memory and cached embeddings. Retrieval uses memoryless, recency, or cosine similarity policies. The trace contains the supplied order and rendered context, a pre-execution snapshot, the ordered model and tool transcript, the final snapshot, and the independent outcome. A state fingerprint detects accidental changes and does not authenticate the producer.

## Detection, diagnosis, and repair

Detection measures paired task success, runtime and tool failures, semantic failures, latency, and costs. Practical thresholds and paired statistical evidence are reported separately. Counterfactual diagnosis replays the failed arm using its exact frozen context. Direct interventions preserve unaffected order and never fill a removed slot via retrieval. The search is budgeted and may prune groups before testing their members.

Repair proposes suppression, replacement, or revalidation. An optional model can propose a known fact, which the engine verifies against the observed contract. Screening uses original and related tasks. One selected repair is then evaluated on the locked repair holdout. Accepted repairs can be activated via an append-only SQLite journal. Rollback restores the previous overlay and leaves original episodes intact.

## Trust and persistence

The optional trust MLP predicts contextual utility and three actions from numerical pre-execution features. Similarity is represented by cosine and availability, together with recency, provenance, and observable compatibility. A hybrid policy applies rule precedence and confidence gates. Trace decisions are auditable.

A workflow binds its run ID to a resolved manifest and input fingerprints. Checksummed JSON holds trial and study artifacts. SQLite indexes publication and checkpoints. Repeating a command reuses verified steps, while an incomplete step can rerun. See the [decision log](architecture_decisions.md) for compatibility and failure boundaries.

## Productization boundary

The [Milestone 1 engineering closure](productization_roadmap.md) covers separate pair evidence, explicit invariant transitions, typed telemetry and bounded joint removal. The original hierarchical diagnosis remains the default. The D1 pilot failed its healthy-control and replay-eligibility gates. Offline verification supplies no live effectiveness estimate.

The [external integration](tau.md) leaves orchestration, state and grading with Sierra. The tau reader projects immutable observations from local results and accepts optional database checks bound to the artifact digest. It matches task and trial before sharing deterministic operation alignment with the internal detector. External comparisons carry no replay or repair authority.

## Callable suites

The [product SDK](getting_started.md) passes a copy of each case input to a synchronous agent and grades the result independently. Suite definitions and revision identities establish comparability. The local reference store uses keyed fingerprints and immutable snapshots, separate from the research experiment archive. Case outcomes, observed behavior and operational failures remain separate. Only research executions meeting replay prerequisites support interventions.

## Portable observation

Optional [trace recording](portable_traces.md) adds a case-local observer at the callable grading boundary. The historical projector reads validated ExecutionTrace objects without restoring state. Portable inspection uses bounded JSON loading, participant-scoped lifecycle correlation and the existing operation aligner. No public playback path dispatches agent code.

## Optional trace export

The [telemetry SDK](observability.md) validates recorded artifacts, projects them through a short-lived in-memory provider and optionally submits the same spans over loopback OTLP. The CLI shares this path. Neither the evaluation gate nor baseline storage depends on delivery.

## Public consumer gate

The [consumer workflow](consumer_ci.md) checks a pinned public policy and distribution on fresh trusted runners. A separate candidate runner returns a bounded answer to the installed CLI through an independently reviewed adapter. The grader never imports the PR. Hosted isolation and merge enforcement require repository-side verification.
