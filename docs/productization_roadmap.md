# Productization roadmap

| Milestone | Status | Exit criterion |
|---|---|---|
| 1. Reliability evidence | Engineering closed by developer approval | Independent evidence, typed telemetry and bounded intervention tests verified offline. Live effectiveness deferred. |
| 2. External benchmark | [Integration engineering closed](tau.md) by developer approval | Import and compare externally controlled runs with unchanged grading and explicit coverage limits. [Plan](external_benchmark_plan.md) |
| 3. Developer experience | [Offline engineering closed](milestone_3_verification.md) by developer approval | Installed CLI and callable gates verified. Developer onboarding completed without timing. Package registration remains open. |
| 4. Recording and comparison | [Offline engineering closed](portable_traces.md) by developer approval | Distinguish requested, rejected and executed operations, playback and fresh inference. |
| 5. Interoperability | [Closed after native Collector verification](observability.md) | Verify optional standards-based export with private content disabled by default. |
| 6. Consumer CI | [Closed locally, private PR checks verified](consumer_ci.md) | Demonstrate passing and failing suites against a trusted reference. |
| 7. Repository polish | [Closed by developer approval](release_review.md) | Verify examples, documentation, licenses and reproducible evidence. |
| 8. Release | [Prepared locally, approval pending](release_notes_0.1.0.md) | Validate distributions and prepare a release checklist. Publication requires explicit approval. |

## Effort-weighted progress

The eight milestones carry 25%, 15%, 20%, 15%, 8%, 7%, 7% and 3% respectively. The first seven are closed, totaling **97% by effort** and 87.5% by count. Release remains open. This estimate does not establish release readiness. Historical equal-count estimates are superseded.

## Milestone 1 closure

[Scripted detector](milestone_1_baseline.md) checks recovered one previously missed requirement. [Scripted diagnosis](milestone_1_diagnosis.md) recovered 5/8 reproducible failures versus 2/8 with singletons. A joint removal broke a related task. These are engineering checks.

**The [D1 live gate](live_development_results.md) failed.** Only 1/4 reference runs and 0/4 candidates delivered correctly. The sole loss occurred under unchanged inputs. None of three designated challenges qualified for replay. Live benefits of the detector, pairwise diagnosis and repair remain unestablished. The separate frozen evaluation is deferred. Keep the pilot closed.

## Milestone 2 closure

The pinned Sierra retail orchestrator and unchanged evaluator scored a custom scripted cancellation 1 then 0. The importer reproduced the native scores and identified the missing write. This verifies external integration engineering only. Two milestones were closed at this checkpoint (40% by effort).

## Research backlog

- Defer execution of upstream training task 34 until a trusted standalone record is available. Reserved task 33 remains off limits, including via combined files.
- Defer live benchmark effectiveness and local capability testing pending separate approval.

- Measure neutral model and tool-use capability on fresh tasks before further costly studies.
- Investigate baseline execution instability under fixed settings.
- Evaluate pairwise diagnosis on new eligible live failures.
- Validate repairs independently, including preservation and rollback.
- Correlate telemetry with requests using verified identities.
- Separate requested, executed and rejected calls, including blocked batches and unmatched responses.
