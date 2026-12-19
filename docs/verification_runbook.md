# Deferred verification and source release runbook

This historical runbook records optional and locked procedures. Consult [progress](progress.md) for completed runs. Do not repeat locked studies. Use the [release checklist](release_review.md) for distribution work. Begin only after explicit approval to install optional dependencies, download models, and run live experiments. Use a source checkout, Python 3.11, uv, and a dedicated local artifact directory. Keep final manifests locked and review artifacts for sensitive data before sharing. No publication command is part of this runbook.

## 1. Check disk and hardware

```bash
df -h .
system_profiler SPHardwareDataType
sw_vers
uv --version
```

For Apple Silicon, confirm the OS meets Ollama's requirements and leave room for both model downloads, the optional environment, and experiment artifacts. Plan for roughly 10 GiB of initial headroom and adjust using the pilot. Stop if downloads or artifacts would exhaust the available volume. [Ollama macOS requirements](https://docs.ollama.com/macos)

## 2. Install optional dependencies

```bash
uv sync --locked --python 3.11 --extra ml --extra notebook --extra yaml
uv run --no-sync python -c 'import torch; print(torch.__version__, torch.backends.mps.is_available())'
```

Expect PyTorch and Jupyter in the checkout environment. CPU training works when MPS is unavailable. Record the PyTorch version and backend in any study.

## 3. Install Ollama and pull models

```bash
curl -fsSL https://ollama.com/install.sh -o /tmp/driftguard-ollama-install.sh &&
  sh /tmp/driftguard-ollama-install.sh
ollama --version
```

If the local service is down, run `ollama serve` in a separate terminal. Then run:

```bash
curl -fsS http://127.0.0.1:11434/api/version
ollama pull qwen3:4b
ollama pull embeddinggemma
ollama list
```

Save the visible model IDs and service version with the study. Use new experiment IDs if either model artifact changes. [Ollama CLI](https://docs.ollama.com/cli)

## 4. Run the previously skipped PyTorch checks

```bash
uv run --no-sync pytest -v -rs -m ml
```

Expect CPU training, checkpoint reload, and inference tests to pass. Record an explicit backend skip if the MPS test is unavailable. Step 5 covers the two remaining live smoke skips.

## 5. Run live chat and embedding smoke tests

```bash
DRIFTGUARD_LIVE_OLLAMA=1 DRIFTGUARD_LIVE_EMBEDDINGS=1 \
  uv run --no-sync pytest -v -rs -m live
```

Expect both tests to pass. The chat test requires an executed payment tool call and a correct independently evaluated ledger. The embedding test verifies nonzero vectors and a relevant retrieval result. Investigate service, model, or contract failures before collecting evidence.

## 6. Run a sequential pilot

```bash
mkdir -p artifacts
/usr/bin/time -l uv run --no-sync driftguard run examples/experiments/live-pilot.json --root artifacts
du -sh artifacts/live-pilot
uv run --no-sync driftguard report live-pilot --root artifacts --format json > artifacts/live-pilot-summary.json
```

The pilot uses one initial task, one matched repetition, one worker, six model turns, eight tool calls, eight diagnosis replays, and ten repair replay executions. It records wall time and compares actual artifact size with the available space. Inspect the original and drifted outcomes, ordered memory, and unchanged replay traces. An absent regression is an inconclusive pilot for diagnosis. Stop before scaling if the service is unstable, replay controls cannot reproduce useful failures, or the observed cost exceeds local capacity.

## 7. Collect real intervention and repair evidence

```bash
uv run --no-sync driftguard run examples/experiments/live-collect-inventory-units.json --root artifacts
uv run --no-sync driftguard run examples/experiments/live-collect-inventory-schema.json --root artifacts
uv run --no-sync driftguard run examples/experiments/live-collect-payment-units.json --root artifacts
```

The collection cases use sequential workers and bounded diagnosis and repair. Prespecify independent units and practical margins before larger studies. Vary repetitions and replay budgets only on development manifests and assign new run IDs. Check that each intended source run has a published diagnosis, paired evidence, and a repair report. A repair can be inconclusive or rejected and remain informative. A run without diagnosis or repair evidence cannot supply that dataset input.

## 8. Build the grouped dataset

```bash
uv run --no-sync driftguard assemble artifacts/trust-dataset.json \
  live-collect-inventory-units live-collect-inventory-schema live-collect-payment-units \
  --root artifacts --embedder ollama
uv run --no-sync python -c 'from pathlib import Path; from driftguard_evals.trust.records import TrustDataset; d=TrustDataset.model_validate_json(Path("artifacts/trust-dataset.json").read_bytes()); print({name:len(getattr(d,name)) for name in ("train","validation","test")})'
```

Audit task families, episode links, cached rows, and evaluation-only evidence. Continue only if train, validation, and test have disjoint usable groups and enough supported targets. Collect more development evidence when groups collapse or the original regression is missing. Reuse of held-out cases for tuning would invalidate the final comparison.

## 9. Train and inspect predictive evaluation

```bash
uv run --no-sync driftguard train artifacts/trust-dataset.json artifacts/trust-training
python3 -m json.tool artifacts/trust-training/metrics.json
```

Expect a new output directory with dataset, configuration, metrics, and checkpoint. CPU is the default. For an approved MPS run, pass a distinct output path and `--config artifacts/mps-config.json` after writing the following config:

```bash
printf '%s\n' '{"device":"mps","seed":42,"epochs":100,"patience":10,"batch_size":32}' > artifacts/mps-config.json
uv run --no-sync driftguard train artifacts/trust-dataset.json artifacts/trust-training-mps --config artifacts/mps-config.json
```

Report missing classes, masked targets, and predictive baselines. Select a checkpoint using development and validation evidence before final evaluation. The checked-in final manifest points at `artifacts/trust-training/checkpoint.pt`.

## 10. Run baselines and ablations on development evidence

The locked final manifest already enables the full comparison matrix. For a separate development dry run of the comparison protocol, create a manifest derived from development cases with the chosen checkpoint and dataset. The following command builds one under the artifact directory with paths resolved from that location:

```bash
uv run --no-sync python - <<'PY'
import json
from pathlib import Path

source = Path("examples/experiments/live-collect-inventory-units.json").resolve()
data = json.loads(source.read_bytes())
for case in data["cases"]:
    case["path"] = str((source.parent / case["path"]).resolve())
data.update(
    run_id="live-development-baselines",
    diagnosis=None,
    repair=None,
    baselines=True,
    checkpoint="trust-training/checkpoint.pt",
    baseline_dataset="trust-dataset.json",
)
with Path("artifacts/development-baselines.json").open("x") as stream:
    json.dump(data, stream, indent=2)
PY
uv run --no-sync driftguard baselines artifacts/development-baselines.json --root artifacts
```

Read comparisons as development measurements. Check budgets, informational access, action costs, and matched settings. The workflow includes learned rule and utility-gate ablations when a checkpoint is available. Scripted and cached executions supply zero independent observations.

## 11. Execute the locked final evaluation

The [frozen final protocol](final_evaluation_protocol.md) governs the approved deterministic-default direction and supersedes the legacy learned-checkpoint example below. Use the new checkpoint-free sealed inputs only after approval, and verify the separate assurance adapter before launch. The following commands remain as historical documentation for the original workflow.

```bash
uv run --no-sync driftguard evaluate examples/experiments/live-final.json --root artifacts
uv run --no-sync driftguard report live-final --root artifacts --format json > artifacts/live-final-summary.json
```

Record held-out task and composed-drift family results without tuning on them. Preserve the resolved manifest, matched traces, baseline comparisons, and checkpoint fingerprint. The included final example uses three repetitions and no declared independent units. It supports descriptive reporting; a larger inference study needs prespecified independent units.

## 12. Export final tables and figure

```bash
uv run --no-sync python examples/export_study.py live-final artifacts/live-final-publication --root artifacts
```

Expect `results.md` and `success.svg`. Check effect direction, denominators, uncertainty, unavailable values, and counts against the recorded artifacts. Compare predictive metrics from `artifacts/trust-training/metrics.json` with downstream outcomes. Record measured results in a reviewed research report after analyzing them. Keep private traces, secrets, and evaluator targets out of public results bundles.

## 13. Run live CLI and notebook walkthroughs

```bash
uv run --no-sync python examples/release_demo.py \
  --manifest examples/experiments/live-collect-inventory-units.json --root artifacts --live
DRIFTGUARD_NOTEBOOK_LIVE=1 \
DRIFTGUARD_DEMO_MANIFEST="$PWD/examples/experiments/live-collect-inventory-units.json" \
DRIFTGUARD_DEMO_ROOT="$PWD/artifacts" \
  uv run --no-sync jupyter lab examples/release_demo.ipynb
```

Run all notebook cells with the project kernel. Expect trace inspection and, when validation accepts a repair, an overlay activation, fresh replay, and rollback. Report no-regression or rejected-repair cases as inconclusive demonstrations.

## 14. Complete source release verification

```bash
uv lock --check
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync pytest -v -rs -m "not live"
uv build
uv run --no-sync python examples/check_distribution.py dist
uv run --no-sync python examples/check_quickstart.py dist/*.whl
release_check="$(mktemp -d /tmp/driftguard-wheel-check.XXXXXX)"
uv venv --python 3.11 "$release_check"
uv pip install --python "$release_check/bin/python" dist/driftguard_evals-0.1.0-py3-none-any.whl
"$release_check/bin/driftguard" --help
git diff --check
git ls-files '*.pyc'
```

Confirm the core GitHub jobs are green after the code is committed and pushed with separate approval. Review the clean install, license files, exact SDK exports, example links, archive contents, and results redaction. The last Git command should return no tracked bytecode. A remote and release destination need developer confirmation before any push, tag, or publication.

## Final evaluation protocol v1

Run the following from the repository root. The old `driftguard evaluate` entry point remains available for manifest-based comparisons. The frozen evaluation uses `driftguard final-evaluation` and its separate seal.

### Offline reproduction

```sh
export UV_CACHE_DIR="${TMPDIR:-/tmp}/driftguard-uv"
DRIFT_EVAL_DRY_ROOT=$(mktemp -d)
DRIFT_EVAL_DRY_HASH=$(uv run --no-sync python examples/final_evaluation_dry_run.py "$DRIFT_EVAL_DRY_ROOT/inputs")
uv run --no-sync driftguard final-evaluation "$DRIFT_EVAL_DRY_ROOT/inputs" \
  --seal-sha256 "$DRIFT_EVAL_DRY_HASH" --output "$DRIFT_EVAL_DRY_ROOT/full" --scripted
uv run --no-sync driftguard final-evaluation "$DRIFT_EVAL_DRY_ROOT/inputs" \
  --seal-sha256 "$DRIFT_EVAL_DRY_HASH" --output "$DRIFT_EVAL_DRY_ROOT/budget-stop" \
  --scripted --scripted-budget 41
uv run --no-sync pytest -v tests/integration/test_final_evaluation.py
```

The fixtures are generated from scratch. Repeat with a fresh output path to compare substantive metrics. Timestamps, elapsed costs, and trace UUIDs vary. Token counts are undefined for scripts. The budget exercise reserves 42 potential chats for the first behavior block and launches zero with a budget of 41.

### Custodian handoff

After review of the implementation, the authorized custodian must prepare a private bundle away from the study output and supply the operator with its path and independently communicated seal SHA-256. The custodian must use `CaseInput`, `Catalog`, `RepairFamily`, `Grade`, `Oracle` and `Preservation` in `src/driftguard_evals/final_eval/inputs.py` as the input schema. The generator above is an example of the file shape using synthetic values only.

1. Before seeing outcomes, assign opaque group and scenario IDs, document connected-component grouping and drift families, and enumerate the development, observation, and training overlap exclusions. Populate excluded linkage tokens, prior episode identities or normalized contents and task signatures where applicable. The checker enforces declared boundaries. Semantic equivalence and the completeness of lineage declarations depend on the custodian audit.
2. Prepare `catalog.json` (behavior tasks and diagnosis nominations), `candidates.json` (array of prespecified repair families), `grades.json` (exact case ID to expected baseline and drifted state mapping), and `oracle.json` (opaque group IDs to independently known regression, implicated and beneficial episode IDs, and memory-remedy status). Leave unknown labels `null` or absent. Use deterministic simulator oracles to certify expected states and observable contract evidence. Keep labels out of task text, profiles, memory, and diagnostic candidate cues.
3. Prepare each preservation case as a separate private JSON file containing `case` and `grade`. In its repair family record enter the relative file path and SHA-256, reserved scenario ID, and the result of `signature(CaseInput.model_validate(case))` from the schema module. Check that exposure and successful unchanged execution are plausible before sealing. Preserve the related family linkage and keep the reserved task out of the screen and all development runs. Seal candidate IDs, scope, and fact provenance. The evaluator writes and hashes screen receipts before reading a preservation file. Failed screens leave that file unopened.
4. On the exact checkout used for launch, after all code changes have been finalized, run the following with `DRIFT_LOCKED_BUNDLE` pointing to the prepared folder. Keep the resulting hash in an independent local record.

```sh
export DRIFT_LOCKED_BUNDLE=/absolute/private/path/to/custodian-bundle
export DRIFT_FINAL_CODE_HASH=$(uv run --no-sync driftguard final-evaluation-code-hash)
export DRIFT_FINAL_PROTOCOL_HASH=$(LC_ALL=C shasum -a 256 docs/final_evaluation_protocol.md | awk '{print $1}')
uv run --no-sync python - <<'PY'
import json
import os
from hashlib import sha256
from pathlib import Path
from driftguard_evals.final_eval.inputs import PROTOCOL

root = Path(os.environ["DRIFT_LOCKED_BUNDLE"])
assert os.environ["DRIFT_FINAL_PROTOCOL_HASH"] == PROTOCOL
seal = {
    "kind": "live",
    "code_sha256": os.environ["DRIFT_FINAL_CODE_HASH"],
    "protocol_sha256": PROTOCOL,
}
for role in ("catalog", "candidates", "grades", "oracle"):
    name = f"{role}.json"
    seal[role] = {"path": name, "sha256": sha256((root / name).read_bytes()).hexdigest()}
data = json.dumps(seal, sort_keys=True, indent=2).encode()
with (root / "seal.json").open("xb") as output:
    output.write(data)
print(sha256(data).hexdigest())
PY
```

The launch process verifies the operator-supplied seal hash, installed evaluator code, protocol identity, the released files, and the provider version and digests. The independent evaluator needs expected states to score each execution. The model receives the task instruction, visible tool contract, and assigned memory. The oracle identity labels are opened only after unscored artifacts have been hashed. Keep the run directory private because raw traces include grades and simulator states.

### Launch after explicit approval

Use the already installed server and frozen models. Keep unrelated clients off the dedicated loopback server while measuring telemetry. Confirm the hash against the custodian’s independent record before assigning it below.

```sh
export DRIFT_LOCKED_BUNDLE=/absolute/private/path/to/custodian-bundle
export DRIFT_LOCKED_SEAL_SHA256=replace_with_custodian_approved_sha256
DRIFT_FINAL_ROOT=$(mktemp -d "$PWD/artifacts/final-v1.XXXXXXXX")
OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NO_CLOUD=1 OLLAMA_DEBUG=1 \
  ollama serve > "$DRIFT_FINAL_ROOT/ollama-server.log" 2>&1 &
DRIFT_OLLAMA_PID=$!
# Once the dedicated server is listening
curl --fail --silent --show-error http://127.0.0.1:11434/api/version
curl --fail --silent --show-error http://127.0.0.1:11434/api/tags
uv run --no-sync driftguard final-evaluation "$DRIFT_LOCKED_BUNDLE" \
  --seal-sha256 "$DRIFT_LOCKED_SEAL_SHA256" --output "$DRIFT_FINAL_ROOT/results" \
  --server-log "$DRIFT_FINAL_ROOT/ollama-server.log" --authorize-live
# After the run and any active request finish
kill "$DRIFT_OLLAMA_PID"
```

The built-in preflight requires Ollama 0.40.22 and both full frozen model digests. The launch requires a fresh output path. For deployment outside the repository, create a private output directory first and pass a new `results` child.

At full catalog coverage, the ceilings are 168 behavior executions, 48 diagnosis replays, and 40 repair executions, or 256 executions before eligibility gates. Six possible turns per execution govern reservations. At most 900 chat attempts can launch in 24 hours, followed by at most the active request’s 360-second timeout. At two chats per execution, 256 executions would use about 512 requests. Previous local mean HTTP times of 53.96–73.7 seconds imply about 7.7–10.5 summed inference hours for 512 chats, or 13.5–18.4 hours at 900. These are development-based estimates. Host pauses, embedding calls, retries inside agent turns, and prompt differences affect wall time.

Previously measured sizes were about 3.12 GB on disk for the two already installed models and 3.18 GB reported by Ollama for loaded models on a 16 GB Apple M2 MacBook Air. Reserve about 1 GiB additional free space as a planning allowance for response bodies, artifacts, and server logs. This is a local estimate and the actual output size depends on token counts and logging.

Inspect `results/scorecard.json`, `results/coverage.json`, `results/requests.jsonl`, `results/traces/`, `results/behavior/`, `results/diagnosis/`, `results/repair/`, and `results/ollama.log`. The server-log window associates observed context-shift and truncation messages with serial requests on a best-effort basis. Timing at the request boundary and missing provider fields can prevent attribution. The preserved log supports audit of those cases. An unobserved token count remains missing.

A missing or inconsistent seal, provider identity, grade, or preservation binding invalidates the affected attempt. Preserve output and stop on integrity errors. Transport and model failures consume requests and remain in the attempted denominators. A reservation failure stops the schedule, and remaining groups are reported with coverage reasons. On interruption keep the partial directory and log. Do not replace failed cases, change gates, overwrite output, or resume by silently repeating an already-started arm. Any restart or repair of a sealed input requires review of the partial evidence and a separately recorded decision.

To verify a completed artifact set locally without calling a model, validate both JSON checksum maps from `results/`.

```sh
uv run --no-sync python - "$DRIFT_FINAL_ROOT/results" <<'PY'
import json
import sys
from hashlib import sha256
from pathlib import Path

root = Path(sys.argv[1])
for manifest_name in ("result-seal.json", "unscored-seal.json"):
    manifest = json.loads((root / manifest_name).read_bytes())
    for name, expected in manifest.items():
        target = (root / name).resolve()
        if not target.is_relative_to(root.resolve()) or sha256(target.read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Invalid artifact: {name}")
print("Evaluation artifact checksums verified.")
PY
```
