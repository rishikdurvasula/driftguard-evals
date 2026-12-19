# What the evidence supports

## Locked live evaluation

The [locked report](research_report.md#final-locked-live-evaluation--protocol-v1--december-2026) and [protocol](final_evaluation_protocol.md) define the cohorts. The alert counts and task comparisons have different denominators.

| Question | Observed result |
|---|---|
| Were alerts correct? | Precision 3/3. No false alerts among four negative cases. |
| How many positives were found? | Recall 3/8. Five positives missed. F1 = 6/11 (54.5%). |
| Did task success improve? | Each drifted comparator scored 18/24. Contract rules recovered 0/6 recency failures. No demonstrated recovery advantage. |
| Did repair pass validation? | 0/4 families accepted. One rejected and three deferred. Screening introduced two regressions among six successful controls. No independent holdout was reached. |

The strongest result for repair was a safety decision. Screening blocked changes that harmed previously successful tasks. Live rollback effectiveness remains unmeasured. The original evaluator is preserved at `research-v1`. See the [verification record](progress.md) for the seal and evaluator hashes. Private inputs are excluded from public builds.

Mandatory learned trust-policy training was dropped because the [split-preserving dataset](research_report.md#consolidated-empirical-findings-and-policy-decision) contained ten reuse, one suppress and one revalidate label across nine groups. Validation contained only reuse and the rare actions lacked cross-split coverage. No independent units were declared. Training would not establish generalization. Deterministic contract rules remain the default.

## Scripted development checks

- [Filing detection](milestone_1_baseline.md#matched-offline-comparison) improved recall from 5/6 to 6/6 when the grader explicitly checked confidentiality. Precision was 5/5 then 6/6. Neither path flagged any of six negatives. This tests a specified invariant on constructed cases.
- [Bounded pair testing](milestone_1_diagnosis.md) recovered 5/8 reproduced failures compared with 2/8 for single removals. Correct joint remedies rose from 0/4 to 3/4. A joint removal broke a related probe.
- The [later live feasibility check](live_development_results.md) failed its prerequisite. Only 1/4 references and 0/4 candidates delivered correctly. None of three designated challenges qualified for replay. These results do not extend the scripted gains to live agents.

## Native upstream integration

The [custom Sierra cancellation case](tau.md#offline-verification) used the native retail orchestrator, tools and database evaluator with scripted participants. Completing cancellation earned reward 1. Omitting it earned 0. This verifies the integration on one custom scenario. No official benchmark score was measured.

## Local developer and infrastructure checks

The [installed CLI](milestone_3_verification.md), [Collector verification](observability.md) and [consumer acceptance record](progress.md#milestone-6--public-consumer-ci) cover packaging, transport and gate behavior. Automated timings cannot substitute for a first-time user's session. The developer completed the guided walkthrough without a timing measurement. Private hosted checks covered the [public cart contract](consumer_ci.md) on Linux and a macOS runner variant.
