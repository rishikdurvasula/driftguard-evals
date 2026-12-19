"""Time a fresh local installation and exercise the installed CLI outside the repo."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def walkthrough(package: Path, offline: bool):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    if offline:
        env["UV_OFFLINE"] = "1"
    elapsed = {}
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        python = root / "env/bin/python"
        cli = root / "env/bin/driftguard"

        def step(name, *cmd, expected=0):
            start = time.perf_counter()
            result = subprocess.run(
                cmd, cwd=root, env=env, text=True, capture_output=True, check=False
            )
            elapsed[name] = time.perf_counter() - start
            if result.returncode != expected:
                raise RuntimeError(
                    f"{name}: {result.returncode} {result.stderr} {result.stdout}"
                )
            return result.stdout

        start = time.perf_counter()
        step("environment", "uv", "venv", "--python", sys.executable, "env")
        step("install", "uv", "pip", "install", "--python", python, package.resolve())
        step("doctor", cli, "doctor")
        step("init", cli, "init")
        step(
            "baseline",
            cli,
            "baseline",
            "--agent",
            "reference",
            "--revision",
            "v1",
            "--approve",
            "--record-dir",
            "before",
        )
        step("pass", cli, "test", "--agent", "reference", "--revision", "v1")
        report = step(
            "regression",
            cli,
            "test",
            "--agent",
            "candidate",
            "--revision",
            "v2",
            "--record-dir",
            "after",
            expected=1,
        )
        elapsed["total"] = time.perf_counter() - start
        assert "removed cart.add" in report and "PASS → FAIL" in report
        print(json.dumps(elapsed))
        print(report)
        step(
            "import",
            python,
            "-I",
            "-c",
            'import driftguard_evals,importlib.util as u; assert u.find_spec("driftguard") is None; from driftguard_evals import sdk; assert all(hasattr(sdk,n) for n in sdk.__all__)',
        )
        data = json.loads(
            step(
                "json",
                cli,
                "test",
                "--agent",
                "candidate",
                "--revision",
                "v2",
                "--format",
                "json",
                expected=1,
            )
        )
        assert data["exit_code"] == 1 and data["cases"][0]["outcome"] == "regression"
        print(json.dumps(data))

        # Any suite import during these inspections fails the installed check.
        (root / "suite.py").write_text(
            "raise AssertionError('unexpected suite load')\n"
        )
        before = "before/cart/two/0.json"
        after = "after/cart/two/0.json"
        observed = {
            p: p.read_bytes()
            for d in ("before", "after", ".driftguard")
            for p in (root / d).rglob("*")
            if p.is_file()
        }
        difference = step("diff", cli, "diff", before, after, expected=1)
        assert "removed cart.add" in difference
        print(difference)
        historical = step("playback", cli, "replay", after, "--mode", "playback")
        assert "recorded FAIL" in historical
        print(historical)
        assert all(p.read_bytes() == value for p, value in observed.items())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    walkthrough(args.package, args.offline)
