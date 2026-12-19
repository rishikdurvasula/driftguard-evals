"""Trusted public-cart preflight and grading. Never import the PR checkout."""

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from approve import PUBLIC_KEY
from contract import parse_answer

from driftguard_evals.callable_suite import Comparison
from driftguard_evals.references import Store
from driftguard_evals.sdk import Report

HERE = Path(__file__).resolve().parent
CART = HERE / "cart"
STATUS = ("pass", "regression", "invalid", "incomplete_or_error")


def answer(encoded: str, run: str, attempt: str, head: str) -> dict:
    prefix = f"{run}.{attempt}.{head}."
    if (
        not re.fullmatch(r"[1-9][0-9]*", run)
        or not re.fullmatch(r"[1-9][0-9]*", attempt)
        or len(encoded) > 11200
        or not encoded.startswith(prefix)
    ):
        raise ValueError
    raw = base64.b64decode(encoded[len(prefix) :], validate=True)
    return parse_answer(raw)


def stage(root: Path, digest: str) -> None:
    src = CART / "reference/baselines/cart"
    names = {"current.json", digest + ".json"}
    if {p.name for p in src.iterdir()} != names:
        raise ValueError
    dest = root / "baselines/cart"
    dest.mkdir(parents=True)
    for name in names:
        path = src / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError
        (dest / name).write_bytes(path.read_bytes())
    (dest / "comparison.key").write_bytes(PUBLIC_KEY)


def check(root: Path, digest: str) -> int:
    key = root / "baselines/cart/comparison.key"
    if (
        not key.is_file()
        or key.read_bytes() != hashlib.sha256(b"driftguard/public/cart/v1").digest()
    ):
        return 3
    actual, snap, _ = Store(root, "cart").read()
    if (
        actual != digest
        or snap.revision != "reference-v1"
        or snap.evaluator_revision != "public-cart-v1"
        or snap.required_invariants != ("exact_cart",)
        or not snap.require_operations
        or set(snap.grades) != {"two"}
    ):
        return 2
    grade = snap.grades["two"]
    if (
        not grade.passed
        or grade.invariants != {"exact_cart": True}
        or not grade.events
        or len(grade.events) != 2
        or any(e.incomplete for e in grade.events)
    ):
        return 3
    return 0


def compare(
    root: Path, digest: str, revision: str, agent: str, data: dict
) -> tuple[int, Comparison | None]:
    command = [
        str(Path(sys.executable).with_name("driftguard")),
        "test",
        "--suite",
        str(CART / "suite.py"),
        "--root",
        str(root),
        "--agent",
        agent,
        "--revision",
        revision,
        "--expected-digest",
        digest,
        "--format",
        "json",
    ]
    result = subprocess.run(
        command,
        cwd=root,
        check=False,
        env={"CART_RESULT": json.dumps(data), "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        timeout=30,
    )
    if result.returncode == 2:
        return 2, None
    report = Report.model_validate_json(result.stdout)
    if (
        result.returncode != report.exit_code
        or report.exit_code not in (0, 1, 3)
        or report.baseline_digest != digest
        or report.candidate_revision != revision
        or report.reference_revision != "reference-v1"
        or report.suite != "cart"
        or len(report.cases) != 1
        or report.cases[0].case != "two"
    ):
        raise RuntimeError
    return report.exit_code, report.cases[0]


def evaluate(root: Path, env, grading: bool) -> tuple[int, Comparison | None]:
    if any(not env.get(k) for k in ("DIGEST", "HEAD_SHA", "POLICY_SHA", "CHECKED_SHA")):
        return 2, None
    digest = env["DIGEST"]
    head = env["HEAD_SHA"]
    if (
        not re.fullmatch("[0-9a-f]{64}", digest)
        or not re.fullmatch("[0-9a-f]{40}", head)
        or not re.fullmatch("[0-9a-f]{40}", env["POLICY_SHA"])
        or env["POLICY_SHA"] != env["CHECKED_SHA"]
    ):
        return 2, None
    if grading and (env.get("PREFLIGHT") != "success" or env.get("PRE_CODE") != "0"):
        return (2 if env.get("PRE_CODE") == "2" else 3), None
    try:
        stage(root, digest)
        code = check(root, digest)
    except (ValueError, OSError):
        return 2, None
    if code:
        return code, None
    # Exercise the existing manifest checks even before candidate execution.
    code, row = compare(root, digest, "reference-v1", "reference", {})
    if code or not row or not row.behavior or row.behavior["assistant"].changes:
        return (3 if code == 3 else 2), None
    if not grading:
        return 0, None
    if env.get("CANDIDATE") != "success":
        return 3, None
    data = answer(env["ANSWER"], env["GITHUB_RUN_ID"], env["GITHUB_RUN_ATTEMPT"], head)
    code, row = compare(root, digest, head, "candidate", data)
    if check(root, digest):
        return 3, None
    return code, row


def summary(code: int, row: Comparison | None, env) -> dict:
    fields = {
        "suite": "cart",
        "policy": env.get("POLICY_SHA"),
        "approved_digest": env.get("DIGEST"),
        "candidate": env.get("HEAD_SHA"),
    }
    for key, size in (("policy", 40), ("approved_digest", 64), ("candidate", 40)):
        if not re.fullmatch(f"[0-9a-f]{{{size}}}", fields[key] or ""):
            fields[key] = None
    fields.update(
        schema_version=1,
        reference="reference-v1",
        case="two",
        outcome=row.outcome if row else "unscored",
        operation_source="self-reported",
        state="unavailable",
        regressions=int(row.regression) if row else None,
        persistent_failures=int(row.outcome == "persistent_failure") if row else None,
        improvements=int(row.outcome == "improvement") if row else None,
        violations=len(row.violations) if row else None,
        first_operation=row.behavior["assistant"].first_divergence
        if row and row.behavior
        else None,
        operational_failure=bool(row.error and row.error != "incomplete_evidence")
        if row
        else code == 3,
        incomplete=bool(row.missing) if row else code == 3,
        status=STATUS[code],
        exit_code=code,
    )
    return fields


def main() -> int:
    grading = sys.argv[1] == "grade"
    if sys.argv[1] not in ("grade", "preflight"):
        return 2
    try:
        with tempfile.TemporaryDirectory() as tmp:
            code, row = evaluate(Path(tmp), os.environ, grading)
    except (
        ValueError,
        KeyError,
        RecursionError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
    ):
        code, row = 3, None
    if grading:
        fields = summary(code, row, os.environ)
        Path("report.json").write_text(json.dumps(fields, sort_keys=True) + "\n")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as out:
            print(
                "## DriftGuard public cart\n\n| Measure | Value |\n|---|---|", file=out
            )
            for key, value in fields.items():
                print(
                    f"| {key.replace('_', ' ')} | {value if value is not None else 'unavailable'} |",
                    file=out,
                )
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        print(f"code={code}\nstatus={STATUS[code]}", file=out)
    return code


if __name__ == "__main__":
    sys.exit(main())
