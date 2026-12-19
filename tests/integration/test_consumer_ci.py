"""Run the actual three public cart interfaces in separate directories."""

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "examples/consumer"
PYTHON = os.environ.get("DRIFTGUARD_CONSUMER_PYTHON", sys.executable)
DIGEST = "92c11874fc18df782397c7a7f71abbcb34cf5e96e61b734a537820d85266e771"
SECRET = "private-SENTINEL-unsafe"


@pytest.fixture
def policy(tmp_path):
    ci = shutil.copytree(SOURCE, tmp_path / "ci")
    env = {
        "HEAD_SHA": "a" * 40,
        "POLICY_SHA": "b" * 40,
        "CHECKED_SHA": "b" * 40,
        "DIGEST": DIGEST,
        "PREFLIGHT": "success",
        "PRE_CODE": "0",
        "CANDIDATE": "success",
        "GITHUB_RUN_ID": "19",
        "GITHUB_RUN_ATTEMPT": "1",
        "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return ci, env


def invoke(cwd, env, *args):
    p = subprocess.run(
        [PYTHON, *args], cwd=cwd, env=env, capture_output=True, timeout=45, check=False
    )
    assert not p.stdout and not p.stderr, (p.stdout, p.stderr)
    return p.returncode


def grade(policy, expected, **changes):
    ci, env = policy
    workspace = ci.parent
    report = workspace / "report.json"
    assert invoke(workspace, env | changes, ci / "gate.py", "grade") == expected
    data = json.loads(report.read_text())
    assert data["exit_code"] == expected
    assert (
        SECRET
        not in report.read_text()
        + (workspace / "summary").read_text()
        + (workspace / "outputs").read_text()
    )
    return data


def run(policy, script, code=0):
    ci, env = policy
    pr = ci.parent / "pr"
    pr.mkdir(exist_ok=True)
    source = pr / "candidate.py"
    source.write_text(script)
    assert invoke(pr, env, "-B", "-E", "-s", ci / "run_candidate.py", source) == code
    if not code:
        env["ANSWER"] = (
            Path(env["GITHUB_OUTPUT"])
            .read_text()
            .splitlines()[-1]
            .removeprefix("answer=")
        )


def snapshot(folder):
    return {
        p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()
    }


@pytest.mark.parametrize("agent,code", [("candidate", 0), ("regressed", 1)])
def test_cart(policy, agent, code):
    ci, env = policy
    before = snapshot(ci)
    assert invoke(ci.parent, env, ci / "gate.py", "preflight") == 0
    run(policy, (ci / "cart" / (agent + ".py")).read_text())
    data = grade(policy, code)
    assert data["regressions"] == data["violations"] == code
    if code:
        assert data["first_operation"] == 2
    assert data == grade(policy, code)
    assert before == snapshot(ci)


def test_untrusted_replacements(policy):
    ci, _ = policy
    before = snapshot(ci)
    run(
        policy,
        """import os, sys
assert sys.flags.isolated and sys.dont_write_bytecode
assert not any(k in os.environ for k in ("GITHUB_TOKEN","GITHUB_OUTPUT","DIGEST","CART_RESULT"))
open("suite.py","w").write("raise SystemExit")
open("current.json","w").write("{}")
print('{"output":["A"],"operations":["cart.add"]}')
""",
    )
    assert grade(policy, 1)["regressions"] == 1
    assert before == snapshot(ci)


def test_failed_agent(policy):
    run(policy, f"raise RuntimeError('{SECRET}')", 3)
    assert grade(policy, 3, CANDIDATE="failure")["operational_failure"]


def test_missing_observations(policy):
    run(policy, 'print(\'{"output":["A","A"]}\')')
    assert grade(policy, 3)["incomplete"]


def test_bad_policy(policy):
    ci, env = policy
    for bad in [{"DIGEST": "0" * 64}, {"CHECKED_SHA": "c" * 40}, {"HEAD_SHA": SECRET}]:
        assert invoke(ci.parent, env | bad, ci / "gate.py", "preflight") == 2
    suite = ci / "cart/suite.py"
    suite.write_text(suite.read_text().replace("public-cart-v1", "unreviewed"))
    assert invoke(ci.parent, env, ci / "gate.py", "preflight") == 2


def test_wrong_key_and_reference(policy, monkeypatch, tmp_path):
    ci, _ = policy
    monkeypatch.syspath_prepend(str(ci))
    monkeypatch.delitem(sys.modules, "gate", raising=False)
    import gate

    gate.stage(tmp_path, DIGEST)
    key = tmp_path / "baselines/cart/comparison.key"
    key.write_bytes(bytes(32))
    assert gate.check(tmp_path, DIGEST) == 3
    key.unlink()
    assert gate.check(tmp_path, DIGEST) == 3
    store = ci / "cart/reference/baselines/cart"
    (store / "extra").touch()
    with pytest.raises(ValueError):
        gate.stage(tmp_path / "bad", DIGEST)
    (store / "extra").unlink()
    (store / "current.json").unlink()
    (store / "current.json").symlink_to(store / (DIGEST + ".json"))
    with pytest.raises(ValueError):
        gate.stage(tmp_path / "bad", DIGEST)


def test_bad_answer(policy, monkeypatch):
    ci, env = policy
    monkeypatch.syspath_prepend(str(ci))
    monkeypatch.delitem(sys.modules, "gate", raising=False)
    import gate

    prefix = "19.1." + env["HEAD_SHA"] + "."
    for raw in [
        b'{"output":[],"output":[]}',
        b'{"output":[],"operations":true}',
        b'{"output":[false]}',
        b'{"output":[],"evaluator":"pass"}',
        b'{"output":[],"../suite.py":"x"}',
        b"PK\x03\x04",
        b"\x80\x04",
        b" " * 8193,
        b"[[]]",
        b"\xff",
        b'{"output":NaN}',
    ]:
        with pytest.raises(ValueError):
            gate.answer(
                prefix + base64.b64encode(raw).decode(), "19", "1", env["HEAD_SHA"]
            )
    assert grade(policy, 3, ANSWER=prefix + base64.b64encode(SECRET.encode()).decode())[
        "incomplete"
    ]
    assert grade(policy, 3, ANSWER="19.2." + env["HEAD_SHA"] + ".e30=")["incomplete"]


@pytest.mark.parametrize(
    "change",
    [
        {"PREFLIGHT": "skipped"},
        {"PRE_CODE": ""},
        {"CANDIDATE": "cancelled"},
        {"CANDIDATE": "skipped"},
        {"ANSWER": ""},
        {"PREFLIGHT": "failure", "PRE_CODE": "2"},
    ],
)
def test_prerequisites(policy, change):
    ci, _ = policy
    run(policy, (ci / "cart/candidate.py").read_text())
    grade(policy, 2 if change.get("PRE_CODE") == "2" else 3, **change)


def test_bounds_and_reference_regeneration(policy):
    ci, env = policy
    run(policy, "print('x'*9000)", 3)
    approved = ci.parent / "approved"
    result = subprocess.run(
        [PYTHON, ci / "approve.py", "--approve", approved],
        env=env,
        capture_output=True,
        check=True,
    )
    assert result.stdout.strip().decode() == DIGEST
    assert snapshot(approved) == snapshot(ci / "cart/reference")


def test_missing_or_corrupt_snapshot(policy):
    ci, env = policy
    path = ci / "cart/reference/baselines/cart" / (DIGEST + ".json")
    path.write_text("{}")
    assert invoke(ci.parent, env, ci / "gate.py", "preflight") == 2
    path.unlink()
    assert invoke(ci.parent, env, ci / "gate.py", "preflight") == 2


def test_no_unvalidated_job_output(policy):
    ci, _ = policy
    run(policy, f"print('{SECRET}')", 3)
    assert not (ci.parent / "outputs").exists()


def test_candidate_symlink(policy):
    ci, env = policy
    script = ci.parent / "candidate.py"
    script.symlink_to(ci / "cart/candidate.py")
    assert (
        invoke(ci.parent, env, "-B", "-E", "-s", ci / "run_candidate.py", script) == 3
    )
