# Comparing external retail agents

DriftGuard reads a local Sierra τ-bench v2.0.0 monolithic Results JSON file without importing tau2, contacting a provider or starting an agent. Use trusted files. The Run object and optional debug logs can contain private tool inputs, outputs and participant settings. Share only reviewed summaries.

```python
from driftguard_evals.integrations.tau import compare_external_runs, read_tau_results

a = read_tau_results("complete.json", revision="complete")
b = read_tau_results("omit.json", revision="omit")
for row in compare_external_runs(a, b):
    print(row.model_dump_json())
```

Pass `state="complete.state.json"` to include optional before/after database checks on the corresponding execution. See the runnable [comparison CLI](../examples/tau_compare.py) and [scripted producer](../examples/tau_scripted.py).

## Evidence contract

- Supply English retail half-duplex JSON at commit `989d3285ae669e49503324bdb9981bf14fccedeb`. Directory indexes, ticks, voice and other revisions are unsupported. Validation covers consumed fields. Commit metadata is a declaration, not an authenticity check.
- Run stores the source path and SHA-256, agent revision, upstream info, canonical task hashes, executions and missing zero-based slots. Missing trial indices stay unpaired. Duplicate IDs and indexed trials fail validation. Different trial counts permit partial coverage.
- A comparison requires equal task definitions, simulator, environment, limits, language context, recorded grading settings and execution seed. Change the declared revision when changing the agent. Unrecorded evaluator options cannot be verified. Freeze them externally. No matching by list position.
- Execution preserves native reward_info including diagnostic components. Only 1 is full success. Missing scores and infrastructure failures have separate categories. Duration deltas use candidate minus baseline seconds. No threshold or statistical inference is applied to timing.
- Inspect operations per participant. A unique later response needs a matching role and call ID. Repeated IDs are ambiguous. Unpaired replies remain available. Explicit execution plus error=false supports success. Returned errors, pre-dispatch rejection, generic returns and unresolved requests remain distinct. Missing messages disable alignment. Differences use one-based positions per participant and omit payloads.
- A trusted state sidecar binds one simulation to the result file digest and each check to participant and call ID. The demo observes the retail database around serial dispatch. Hash changes show a net change within that interval. They say nothing about intermediate writes or external effects. Ordinary returns leave state unknown. No replay snapshots, causal findings or automatic repair are produced.

## Offline verification

AI-assisted engineering check on an **original scenario**, custom-cancel. The actual Sierra orchestrator, retail tools, database, policy, native ALL evaluator and Results writer ran with scripted participants. The database was initialized separately for each revision. Only DB was in the reward basis. No judge or model ran. The scripts use known fixture inputs and do not demonstrate agent reasoning or policy compliance.

| Revision | Seed / trial | Native DB / reward | Assistant calls | DB changed | Termination |
|---|---|---|---|---|---|
| complete | 42 / 0 | 1 / 1 | email lookup, order lookup, cancellation | third call | user_stop |
| omit | 42 / 0 | 0 / 0 | email lookup, order lookup | none | user_stop |

DriftGuard reported `new_failure`, delta −1, first assistant divergence 3, removed `cancel_pending_order`, no user tool differences. Native reward payloads, durations, termination, response IDs, contents and error flags matched the import. The intervention was scripted independently of the comparison.

The prior [metadata review](external_benchmark_plan.md) identified training task 34 as DB-only. Automatic approval review rejected streaming the combined tasks file because it would access reserved test task 33. No task file was acquired. A standalone pinned training record with verifiable provenance is needed to verify its effective reward basis and execute that case. No official score or live model result is available.

## Reproduce the custom check

Use a fresh private directory under artifacts from the repository root. The [upstream MIT license](https://github.com/sierra-research/tau2-bench/blob/989d3285ae669e49503324bdb9981bf14fccedeb/LICENSE) was checked before execution. Keep its notices and data local. No separate retail redistribution grant was established.

```sh
set -e
project="$PWD"
mkdir -p artifacts
D=$(mktemp -d "$project/artifacts/tau-offline.XXXXXXXX")
cd "$D"
export UV_CACHE_DIR="$D/cache" UV_PYTHON_DOWNLOADS=never
git clone --filter=blob:none --no-checkout --depth 1 --branch v2.0.0 https://github.com/sierra-research/tau2-bench.git upstream
cd upstream
test "$(git rev-parse HEAD)" = 989d3285ae669e49503324bdb9981bf14fccedeb
git sparse-checkout init --no-cone
git sparse-checkout set --no-cone /src/ /LICENSE /README.md /pyproject.toml /uv.lock /data/tau2/domains/retail/db.json /data/tau2/domains/retail/policy.md
git checkout --detach HEAD
uv export --frozen --no-dev --no-emit-project --format requirements-txt > ../requirements.txt
cd ..
uv venv --python 3.13 env
# macOS universal wheel for the upstream audioop import on Python 3.13
echo 'audioop-lts==0.2.2 --hash=sha256:fd3d4602dc64914d462924a08c1a9816435a2155d74f325853c1f1ac3b2d9800' > audio.txt
uv pip install --python env/bin/python --require-hashes --only-binary :all: -r requirements.txt -r audio.txt
uv pip check --python env/bin/python
env -i PATH=/usr/bin:/bin HOME="$D" PYTHONPATH="$D/upstream/src" \
  TAU2_DATA_DIR="$D/upstream/data" LITELLM_LOCAL_MODEL_COST_MAP=True HF_HUB_OFFLINE=1 \
  env/bin/python "$project/examples/tau_scripted.py" > native.log 2>&1
cd "$project"
uv run python examples/tau_compare.py "$D/complete.json" "$D/omit.json" \
  --baseline-revision complete --candidate-revision omit \
  --baseline-state "$D/complete.state.json" --candidate-state "$D/omit.state.json"
```

The isolated run used about 425 MiB including cache, source and outputs, below 5 GiB. The environment had 75 compatible packages. The PyPI metadata review covered 76 lock entries across platforms plus the PSF-licensed audioop backport. Advisory records affected certifi, filelock, fsspec, litellm, multidict and starlette. Hash checks protect artifact integrity only. Keep this environment away from services, credentials and untrusted inputs. The example clears inherited settings and blocks Python socket connections, DNS and sendto via an audit hook. This is no OS sandbox. Review dependencies again before any networked use.

## Live feasibility

The native environment exposed 16 tools, 12,311 characters of JSON schemas and 6,699 policy characters before conversation, system wrappers and results. These are character counts. Actual token fit remains unknown. The installed LiteLLM Ollama chat adapter forwards tools, while upstream enables parameter dropping. Required tool choice and local model behavior remain unverified. Even this simple case requires identification, lookup, confirmation and a valid write. Task 34 requirements beyond prior grading metadata remain unverified.

Defer the larger study and proceed to developer experience after review. If separately approved, use the existing local model directly with a loopback-only adapter on three neutral operations twice each, one worker, six chat starts total, 15 minutes, 512 generated tokens per start, no retries. Require full prompt fit and 6/6 valid round trips with expected state effects. Stop on the first failure, overflow, duplicate write or external routing attempt. No benchmark episode is included in this budget.
