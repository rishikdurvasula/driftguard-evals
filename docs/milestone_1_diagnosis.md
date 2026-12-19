# Milestone 1 · scripted diagnosis study

Run `uv run --no-sync python examples/development_diagnosis.py` in the checkout. The script creates temporary isolated archives and prints JSON with per-case findings and totals. The two schedules use the same archived drifted input and separate, initially empty deterministic replay caches. Scripts and checks were implemented with AI assistance. No locked inputs or live models are needed.

Use `diagnosis_blocker(trace, supports_removal=True)` from the SDK to preflight trace availability, source termination, task outcome and memory support. Absent snapshots or unsupported capabilities prevent diagnosis. Invalid archived inputs still raise integrity errors. Pass `pair_limit=3` to `diagnose_trial` and inspect `report.findings`. A missing findings field denotes the legacy schedule. Replay mismatch means an exact control diverged, while a non-reproducing failure means the unchanged control succeeded. Neither supplies attribution. Read all reasons, including operational failure, exclusions and unsupported attribution. First observed tool divergence is descriptive only.

## Cohort and eligibility

Ten filing fixtures include one healthy source and nine failures. One original stale-memory failure has a known direct remedy but the unchanged replay already succeeds. It is excluded from attribution. Eight failures reproduced exactly. Singleton and bounded modes share the same controls, requirements and budgets by design, with no responses reused across modes. Each attempted case allows 12 replay slots except the four-slot budget challenge. Each complete contrast consumes two slots, including cache hits. A failed control consumes one slot and stops before treatment.

| Scripted endpoint | Singleton | Bounded |
|---|---:|---:|
| Exact reproduction among failed sources | 8/9 | 8/9 |
| Correct individual remedy among eligible single targets | 2/2 | 2/2 |
| Correct joint remedy among eligible joint targets | 0/4 | 3/4 |
| Recovery among reproduced failures | 2/8 | 5/8 |
| Unsupported individual findings | 0/2 | 0/2 |
| Unsupported joint findings | undefined (0/0) | 0/3 |
| Logical singleton / joint trials | 14 / 0 | 14 / 4 |
| Replay slots used | 29/100 | 37/100 |
| Fresh agent executions | 23 | 27 |
| Scripted model calls | 46 | 54 |
| Cache hits, all reused controls | 6/29 | 10/37 |
| Contrasts excluded by budget | 0 | 1 |

Costs cover diagnosis only. Four more contrasts required four additional executions and eight additional scripted calls. The missing joint hit was excluded by the short budget. The irrelevant-memory and environment faults did not recover. Tests independently remove notes through direct execution. They check redundant stale instructions, a conditional fallback that changes the failure mechanism and a useful indexing reminder. The related-task probe passed with its original context and failed after one identified joint removal. This probe is a separate scripted safety counterexample, not a repair validation round. The fixtures share a small simulator and intentionally constructed effects. These results cannot estimate live performance or compare against the full legacy hierarchy.

With k selected episodes, p as the pair cap, r rounds and B replay slots, at most k + min(p, k(k−1)/2) contrasts can be planned before budget gating. Only failed singleton targets enter the lazy combinations iterator. Completed contrasts are limited to floor(B/(2r)). Context construction scans the supplied episodes for each scheduled removal. Candidate prioritization for larger contexts already sorts by observed lexical overlap. No quadratic pair list is built. Allocation order can hide later pairs.

Separate edge tests cover nonadjacent targets, cap and odd-budget exhaustion, cache reuse across calls, uncached repeated rounds, unavailable adapters, changed control messages, generation failures and late mismatch. A partial pilot cannot endorse a removal.
