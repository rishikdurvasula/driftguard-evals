# Troubleshooting

| Symptom | Check |
|---|---|
| Missing or wrong CLI | Activate the clean environment, inspect `command -v driftguard` and run `driftguard doctor`. Use the distribution and import names in [getting started](getting_started.md). |
| Baseline already exists | Check the active digest and review any change before using explicit replacement. Never regenerate a baseline in a candidate job. |
| Writer busy after interruption | Stop writers, verify nobody holds the store and back it up privately. Only remove an empty stale `.writer` directory using `rmdir` after confirmation. Preserve the pointer, key and snapshots. |
| Exit 1 or 3 | Inspect the case report. Exit 1 indicates a regression. Exit 3 can indicate failure to execute or insufficient evidence. |
| Installed package lacks modules | Use an external build cache and run the [distribution checks](release_review.md#distribution-checks) before installing. |
| Run ID already exists with different inputs | Resume with the original manifest and artifact paths, or assign a new run ID. Preserve archived final runs. |
| Archive checksum mismatch | Keep the original evidence. Restore the complete verified artifact directory or start a new run. A partial index can be rebuilt from an intact checksummed archive. |
| Tool reports success and evaluator rejects the task | Compare the intended ledger or stock to the exact recorded tool arguments and final state. A successful call can apply the wrong unit or amount. |
| Optional import or model is unavailable | The scripted workflow requires neither. For approved later execution, use the optional group and model setup in the [runbook](verification_runbook.md). |
| No diagnosis, repair, or dataset was produced | Check that the baseline succeeded, the drifted arm failed, and the failure trace actually supplied memory. A repair can also be rejected by a held-out gate. |
| Insufficient grouped data | Collect additional independent development cases with disjoint task, episode, and intervention families. Duplicate runs do not create new groups. |
| Notebook cannot find the example | Launch from the source checkout or its `examples` directory and select its Python environment. Use the CLI walkthrough if a notebook kernel is unavailable. |
| Checkout reports local bytecode files | Generated Python bytecode is ignored. Check `git ls-files '*.pyc'` to detect any tracked copies. |

For a reproducible issue, share the smallest synthetic manifest and the documented command. Review and redact any trace before attaching it.
