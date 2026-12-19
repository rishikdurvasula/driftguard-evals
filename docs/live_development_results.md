# Venue routing D1 · live development results

**Feasibility stopped after 4/12 groups.** Only 1/4 baseline tasks succeeded. No prespecified diagnosis case had a successful baseline followed by a clean semantic failure. Both detectors flagged the same loss on the unchanged control. The pilot provides no estimate of improvement from pairwise diagnosis or repair assurance.

## Conditions and verification

The [plan](live_development_protocol.md) and [runner](../examples/live_development.py) were hashed before launch. Twelve independent fixture checks exercised baseline delivery, current routing, old-route behavior, confidentiality violations and night access with scripted calls. Mocked transport exercised both gate outcomes and reservation failure. These checks validate implementation paths only. AI assistance was used for implementation and reporting.

Ollama 0.40.22 served Qwen3 4B Q4_K_M locally, digest `359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`. All six manifest-referenced blobs matched sizes and SHA-256. Apple M2 with 16 GiB unified memory, 47% reported free and 38 GiB available disk. One worker, cloud disabled, temperature zero, seed 42, thinking disabled, 4096 context and prediction limits, 360 s timeout, four turns and four tool calls. Recency retrieval limited to three episodes, with one or two supplied. Live replay cache disabled.

## Live observations

| Pair | Reference | Candidate | Chats | Prompt / generated tokens | Chat seconds |
|---|---|---|---:|---:|---:|
| V01 unchanged | Correct private dispatch | No dispatch | 3 | 3251 / 3947 | 173.67 |
| V02 single | No dispatch | Five calls requested, batch blocked | 2 | 538 / 4624 | 240.70 |
| V03 redundant | No dispatch | Legacy route J3 sent to overflow | 3 | 2159 / 2756 | 171.43 |
| V04 conditional | No dispatch | No dispatch | 2 | 550 / 2687 | 194.64 |

The V01 prompts, tools, starting fingerprint and model settings matched. The behavior changed anyway. This is an observed loss without an assigned drift cause. V02 exceeded the four-call budget and executed none. V03 completed a tool operation but failed the task. V04 produced no executed tool difference. Six of eight executions made no tool call, five after normal completion and one after the runtime limit. The two executed tools returned successfully.

The healthy gate failed. Privacy evidence was available in all four pairs. No confirmed provider failure or attributable positive context event triggered the generation gate, but context evidence was incomplete. The exact-semantic condition failed at eligibility, before any control replay. No attempts were repeated. V05–12 were withheld.

## Measurement and interpretation

Reference success was 1/4 (25%) and candidate success 0/4 (0%). Regrading requires exactly one correct private ledger entry. Both paths saw 1/4 losses and 3/4 persistent failures. Each had TP/FP/TN/FN of 1/0/3/0, precision 1/1, recall 1/1 and F1 2/2. Here a true negative means no newly lost success. Both paths rely on the same resulting state, so agreement with ledger regrading has limited evidential value. The single alert occurred with unchanged inputs. It cannot demonstrate drift specificity. Neither method caught an additional loss.

The companion evidence identified 2/4 executed-call differences, one removal and one addition. No violation occurred (0/8), including six empty ledgers. Invariant sensitivity and false alerts on harmless successful changes are undefined (0/0). No pair had incomplete correctness evidence. Operational alerts covered runtime failure in V02, latency in V03 and V04, and additional calls in V03. There were no tool errors (0/2 executed calls). V02 illustrates that a rejected batch appears in the requested calls and runtime status, outside the executed-call diff.

Of six planned diagnosis challenges, three were reached. Zero of three met entry criteria. Exact reproduction, non-reproduction, singleton and joint attribution, recovery, unsupported recommendations and hierarchy performance are undefined. No eligible contrast was budget-excluded. The five supplied singleton candidates and two possible two-note combinations across V02–04 received no intervention. No related probes, holdouts, acceptances or activations occurred. Retention, preservation, new repair failures and rollback rates are undefined. No inference cost was spent on diagnosis or repair.

## Cost and telemetry

8/104 executions, 10/240 chat attempts, 780.60 s elapsed of six hours. All 10 requests returned with complete token counts. Prompt 6498, generated 14014, total 20512. Summed chat time 780.43 s, median 81.27 s and nearest-rank p95 128.22 s (the maximum for ten calls). Zero caps, timeouts or transport errors. The log had ten explicit zero truncation flags and no context-shift lines. Association by time alone was disallowed. Truncation was ambiguous for 10/10 requests and shift status unavailable for 10/10. Scoring reused the same traces with no additional model calls. No speed comparison is supported.

## Reproduction and decision

Private root `artifacts/venue-d1.Ih6YMT1c` includes hardware and provider metadata, server log, tests, score, request records, raw replies, per-group archives and summary. From the repository root run these offline checks.

```sh
uv run --no-sync python examples/live_development.py
uv run --no-sync python examples/score_live_development.py artifacts/venue-d1.Ih6YMT1c/results
uv run --no-sync pytest -v tests/integration/test_live_development.py
```

Do not continue this cohort. A new expensive evaluation is premature. First establish repeatable tool use on fresh neutral development tasks under separate approval. A future independent custodian could freeze 12 new groups in two different domains, each with one stable control, one harmless change, one single-memory, one redundant, one conditional and one memory-independent case. Balance privacy challenges across domains. Seal requirements, corrective target sets and four related tasks before running. Use two seeds, one shared comparison prefix and no tuning or case replacement. Require successful unchanged controls and meaningful semantic eligibility before spending the diagnosis allocation. Reject broad effectiveness claims when denominators are sparse.
