# Experimental protocol

## Matched trials

Hold scenario instructions, initial state, corpus, model settings, seed schedule, and budgets fixed across arms. Vary the registered environment behavior or the specified memory intervention. Record model calls, executed tools, operational and semantic failures, task outcomes, wall time, and intervention cost. Profile comparisons may use different evaluator reference ledgers when the permitted execution changes.

Use trial pairs for comparisons. Prespecify independent units, practical margins, and stopping criteria. Repeated deterministic commands and cached executions never increase the independent sample size. Use sequential runs for latency comparisons and report concurrent runs separately.

## Baselines and ablations

- Memoryless, recency, and cosine similarity compare how the agent selects available episodes.
- Observable version and contract rules use public behavior metadata and active schemas, with no privileged labels.
- Observational utility learns from exposure and control outcomes. Such associations can be confounded.
- Counterfactual rule and learned trust policies use verified intervention evidence from development data.
- Compare unchanged retrieval, diagnosis-only suppression, a validated repair, hybrid learned trust, disabled rule overrides, and the unavailable utility-gate ablation. Describe which inputs and computation each variant receives.

## Holdout boundaries and outputs

Keep related tasks, episode families, and intervention families together. Reserve repair holdouts for a single selected candidate and exclude them from trust supervision. Fit features and select checkpoints using development and validation splits. Lock final tasks, drift families, model settings, and metrics before final execution. Registration, draft repair experiments, and benchmark truth stay outside final model inputs.

Use the pilot in the [verification runbook](verification_runbook.md) to estimate cost and inspect evidence quality. Report coverage, effect sizes, practical decisions, and uncertainty or explicit unavailability. Preserve the resolved manifest, model versions, reports, sanitized summaries, and reproducible export commands. The [research report](research_report.md) records the completed locked evaluation. See [results by cohort](results.md) for the later development checks.
