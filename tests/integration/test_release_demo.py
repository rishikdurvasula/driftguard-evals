"""Exercise release documentation code without installing notebook or model extras."""

import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "examples"


def test_release_cli_walkthrough_and_reporting(tmp_path):
    root = tmp_path / "artifacts"
    result = subprocess.check_output(
        [sys.executable, str(EXAMPLES / "release_demo.py"), "--root", str(root)],
        cwd=ROOT,
        text=True,
    )
    demo = json.loads(result)
    assert demo["demonstration"] == "scripted engineering verification"
    assert (
        demo["regression"]["baseline_success"]
        and not demo["regression"]["drifted_success"]
    )
    assert demo["diagnosis"]["ranked_episodes"]
    assert demo["repair"]["decision"] == "accepted"
    assert demo["repair"]["held_out"]["exposed_control_successes"] > 0
    assert (
        demo["overlay"]["replay_success"]
        and demo["overlay"]["rollback_restored_context"]
    )
    assert Path(demo["overlay"]["journal"]).is_file()

    output = tmp_path / "rendered"
    command = [
        sys.executable,
        str(EXAMPLES / "export_study.py"),
        "scripted-demo",
        str(output),
        "--root",
        str(root),
    ]
    rejected = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rejected.returncode and "engineering evidence" in rejected.stderr
    subprocess.run([*command, "--allow-scripted"], check=True)
    assert "Scripted engineering fixture" in (output / "results.md").read_text()
    assert ElementTree.parse(output / "success.svg").getroot().tag.endswith("svg")


def test_notebook_structure_and_underlying_code(tmp_path):
    notebook = json.loads((EXAMPLES / "release_demo.ipynb").read_bytes())
    assert notebook["nbformat"] == 4
    assert notebook["metadata"]["kernelspec"]["name"] == "python3"
    cells = notebook["cells"]
    assert len({cell["id"] for cell in cells}) == len(cells)
    code = [cell for cell in cells if cell["cell_type"] == "code"]
    assert code and all(
        cell["outputs"] == [] and cell["execution_count"] is None for cell in code
    )
    script = "\n\n".join("".join(cell["source"]) for cell in code)
    env = {
        **os.environ,
        "DRIFTGUARD_DEMO_ROOT": str(tmp_path),
        "DRIFTGUARD_DEMO_MANIFEST": str(EXAMPLES / "experiments" / "demo.json"),
        "DRIFTGUARD_NOTEBOOK_LIVE": "0",
    }
    output = subprocess.check_output(
        [sys.executable, "-c", script], cwd=EXAMPLES, env=env, text=True
    )
    assert "scripted engineering verification" in output
    assert "recovered_and_rolled_back" in output
    assert "Matched pairs: 10" in output


def test_live_walkthrough_requires_explicit_flag():
    live = EXAMPLES / "experiments" / "live-pilot.json"
    result = subprocess.run(
        [sys.executable, str(EXAMPLES / "release_demo.py"), "--manifest", str(live)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode and "explicit approval" in result.stderr
