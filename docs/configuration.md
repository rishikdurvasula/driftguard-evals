# Experiment configuration

Use JSON with the core package. YAML is available with the optional `yaml` extra and safe loading. Manifests name adapters in the explicit registry supplied by the caller. They cannot import a Python module or function.

The [scripted manifest](../examples/experiments/demo.json) is a complete example.

| Field | Meaning |
|---|---|
| `run_id` and `mode` | Stable run key and active partition. Modes are `exploratory`, `train`, `validation`, and `final`. |
| `model`, `embedder`, `hypothesis_model` | Named adapters and validated options. Use the scripted chat and token embedder for offline verification. |
| `cases` | Paths relative to the manifest, task and drift family IDs, partition, and optional controlled reporting truth. |
| `memories` | Seed episodes with stable UUIDs and provenance, ordered newest first. |
| `trials` | Seed, repetitions, max workers, model-turn and tool-call budgets, retrieval policy, and practical regression thresholds. |
| `independent_pairs` | Explicit, prespecified independent units. Scripted pairs are excluded from inference even when IDs are supplied. |
| `diagnosis`, `repair` | Optional stage configuration including replay budgets, adaptive stopping, and repair gates. Repair needs related and repair-holdout cases. |
| `baselines`, `checkpoint`, `baseline_dataset` | Enable comparisons, point at a fitted trust checkpoint, and supply its dataset for split and fingerprint checks. |

Use `max_workers: 1` for latency comparisons. Larger values can improve throughput, but timing then includes contention. An example single-run budget is one matched repetition, six model turns, eight tool calls, and eight diagnostic replays. See the [live pilot](../examples/experiments/live-pilot.json).

Final task families and exact input duplicates must be disjoint from development partitions. Set `held_out_drift_families: true` when final drift families must also be disjoint. Validation and final manifests disable diagnosis and repair tuning. Report-only truth and grader targets stay outside model prompts.

A run ID is bound to the resolved configuration and input fingerprints. Reuse it to resume the same run. Use a new ID when changing the inputs, budgets, registry revisions, or locked checkpoint. Relative scenario, checkpoint, and dataset paths resolve from the manifest directory.
