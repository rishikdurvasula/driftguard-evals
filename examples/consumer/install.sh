#!/usr/bin/env bash
# Run only from a verified, clean policy checkout, in an empty runner workspace.
set -euo pipefail
wheel=policy/approved/driftguard_evals-0.1.0-py3-none-any.whl
[[ "$WHEEL_SHA" =~ ^[0-9a-f]{64}$ && -f "$wheel" && ! -L "$wheel" ]] || exit 2
printf '%s  %s\n' "$WHEEL_SHA" "$wheel" | sha256sum -c - || exit 2
uv venv --python 3.11 .venv
uv pip install --python .venv/bin/python --only-binary :all: --require-hashes -r policy/ci/requirements.txt
uv pip install --python .venv/bin/python --no-deps --no-index "$wheel"
uv pip check --python .venv/bin/python
.venv/bin/python -I -c 'from importlib.metadata import version; import sys; sys.exit(0 if version("driftguard-evals")=="0.1.0" else 2)'
