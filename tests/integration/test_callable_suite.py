"""Product gates use ordinary external functions and private local references."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from driftguard_evals import product_cli, references
from driftguard_evals.cart_example import candidate, reference, suite
from driftguard_evals.cli import main
from driftguard_evals.sdk import Case, Operation, Result, Suite, Verdict, baseline, test

SECRET = "private-token-do-not-print"


def record(root, s=suite, agent=reference, **kwargs):
    return baseline(s, agent, revision="v1", approve=True, root=root, **kwargs)


def run(root, s=suite, agent=candidate):
    return test(s, agent, revision="v2", root=root)


def simple(evaluator=lambda c, r: Verdict(passed=r.output == c.expected), **kwargs):
    return Suite(
        id="external",
        evaluator=evaluator,
        evaluator_revision="check",
        cases=[
            Case(id="first", input=1, expected=1),
            Case(id="second", input=2, expected=2),
        ],
        **kwargs,
    )


def test_gate(tmp_path):
    digest = record(tmp_path)
    files = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert run(tmp_path, agent=reference).exit_code == 0
    report = run(tmp_path)
    assert report.exit_code == 1 and report.baseline_digest == digest
    assert report.cases[0].behavior["assistant"].first_divergence == 2
    assert "removed cart.add" in report.text()
    assert files == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}


def test_input_isolation(tmp_path):
    def mutate(data):
        data.clear()
        return Result(output=["A", "A"], operations=[])

    record(tmp_path, agent=mutate)
    assert suite.cases[0].input["quantity"] == 2
    assert run(tmp_path, agent=reference).exit_code == 0


def test_approval_and_known_failures(tmp_path):
    with pytest.raises(ValueError, match="approval"):
        baseline(suite, reference, revision="a", root=tmp_path)
    with pytest.raises(ValueError, match="failing"):
        record(tmp_path, agent=candidate)
    record(tmp_path, agent=candidate, allow_failures=True)
    same = run(tmp_path)
    assert same.exit_code == 0 and same.cases[0].outcome == "persistent_failure"
    assert run(tmp_path, agent=reference).cases[0].outcome == "improvement"


def test_preflight(tmp_path):
    with pytest.raises(ValueError, match="Duplicate"):
        Suite(
            id="a",
            cases=suite.cases * 2,
            evaluator=suite.evaluator,
            evaluator_revision="v1",
        )
    with pytest.raises(ValueError, match="Missing"):
        run(tmp_path)
    record(tmp_path)
    for change in (
        {"evaluator_revision": "new"},
        {"require_operations": False},
        {"cases": (Case(id="two", input={}, expected=[]),)},
    ):
        with pytest.raises(ValueError, match="Incompatible"):
            run(
                tmp_path,
                suite.model_copy(update=change),
                lambda _: pytest.fail("unexpected dispatch"),
            )
    with pytest.raises(ValueError, match="Unexpected"):
        test(suite, reference, revision="v2", root=tmp_path, expected_digest="a" * 64)


def test_incomplete(tmp_path):
    record(tmp_path)
    row = run(tmp_path, agent=lambda _: ["A", "A"])
    assert row.exit_code == 3 and row.cases[0].missing == ("operations",)


@pytest.mark.parametrize("invalid", [None, False, {}, "pass"])
def test_missing_grade(tmp_path, invalid):
    s = simple()
    record(tmp_path, s, int)
    report = run(tmp_path, simple(lambda c, r: invalid), int)
    assert report.exit_code == 3 and report.cases[0].candidate is None


def test_mixed(tmp_path):
    def broken(x):
        if x == 2:
            raise RuntimeError(SECRET)
        return 0

    s = simple()
    record(tmp_path, s, int)
    report = run(tmp_path, s, broken)
    assert report.exit_code == 3 and report.cases[0].outcome == "regression"
    assert report.cases[1].error == "agent_failure"
    assert SECRET not in report.model_dump_json()
    assert (
        run(tmp_path, simple(lambda c, r: 1 / 0), int).cases[0].error
        == "evaluator_failure"
    )


def test_invariant(tmp_path):
    def check(c, r):
        return Verdict(
            passed=True, invariants={"stock": r.output > 0} if r.output else {}
        )

    s = simple(check, required_invariants=["stock"])
    record(tmp_path, s, int)
    report = run(tmp_path, s, lambda x: -1)
    assert report.exit_code == 1 and report.cases[0].new_violations == ("stock",)
    assert run(tmp_path, s, lambda x: 0).exit_code == 3


def test_operation_privacy(tmp_path):
    def agent(x):
        return Result(
            output=x,
            operations=[
                Operation(
                    participant="assistant",
                    name="lookup",
                    call_id=SECRET,
                    arguments={"key": SECRET},
                    status="executed",
                    response=SECRET,
                )
            ],
        )

    s = simple()
    record(tmp_path, s, agent)
    assert SECRET not in run(tmp_path, s, agent).model_dump_json()
    assert all(SECRET not in p.read_text() for p in tmp_path.rglob("*.json"))


def test_corruption(tmp_path):
    digest = record(tmp_path)
    path = next(tmp_path.rglob(digest + ".json"))
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="corrupt"):
        run(tmp_path)


def test_replace(tmp_path, monkeypatch):
    old = record(tmp_path)
    for expected in (None, "0" * 64):
        with pytest.raises(ValueError, match="replace"):
            record(tmp_path, replace=expected)

    def interrupt(*args):
        raise OSError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(references.os, "replace", interrupt)
        with pytest.raises(OSError):
            record(tmp_path, replace=old)
    assert run(tmp_path).baseline_digest == old
    new = record(tmp_path, replace=old)
    assert new != old and next(tmp_path.rglob(old + ".json")).exists()
    assert run(tmp_path).baseline_digest == new


def test_concurrent(tmp_path):
    old = record(tmp_path)
    entered, release = Event(), Event()

    def delayed(data):
        entered.set()
        assert release.wait(5)
        return reference(data)

    with ThreadPoolExecutor(1) as pool:
        job = pool.submit(record, tmp_path, suite, delayed, replace=old)
        try:
            assert entered.wait(5)
            with pytest.raises(ValueError, match="busy"):
                record(tmp_path, replace=old)
            assert run(tmp_path).baseline_digest == old
        finally:
            release.set()
        published = job.result()
        assert run(tmp_path).baseline_digest == published


def test_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    args = ["--agent", "reference", "--revision", "v1"]
    assert main(["init"]) == 0
    assert main(["init"]) == 2
    assert main(["test", *args]) == 2
    assert main(["baseline", *args, "--approve"]) == 0
    assert main(["test", *args]) == 0
    assert main(["test", "--agent", "candidate", "--revision", "v2"]) == 1
    assert "removed cart.add" in capsys.readouterr().out
    with open("suite.py", "a") as f:
        f.write(
            f'\ndef broken(data):\n    print("{SECRET}")\n    raise ValueError("{SECRET}")\n'
        )
    assert (
        main(["test", "--agent", "broken", "--revision", "v2", "--format", "json"]) == 3
    )
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err and json.loads(out.out)["exit_code"] == 3


def test_collision(monkeypatch):
    monkeypatch.setattr(
        product_cli.metadata,
        "packages_distributions",
        lambda: {"driftguard_evals": ["driftguard-evals", "other"]},
    )
    assert main(["doctor"]) == 2


def test_unresolved_required_observation(tmp_path):
    record(tmp_path)

    def incomplete(data):
        return Result(
            output=["A", "A"],
            operations=[
                Operation(
                    participant="assistant",
                    call_id="a",
                    name="cart.add",
                    arguments={},
                    status="unresolved",
                )
            ],
        )

    assert run(tmp_path, agent=incomplete).exit_code == 3


def test_async_and_failed_replacement(tmp_path):
    async def later(data):
        return 1

    digest = record(tmp_path)
    with pytest.raises(ValueError, match="synchronous"):
        run(tmp_path, agent=later)
    with pytest.raises(RuntimeError, match="agent_failure"):
        record(tmp_path, agent=lambda x: 1 / 0, replace=digest)
    assert run(tmp_path).baseline_digest == digest


def test_changed_secret(tmp_path):
    record(tmp_path)
    next(tmp_path.rglob("comparison.key")).write_bytes(b"x" * 32)
    with pytest.raises(ValueError, match="corrupt"):
        run(tmp_path)


def test_cli_invalid_suite(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "suite.py").write_text(f'raise ValueError("{SECRET}")')
    assert (
        main(["test", "--agent", "candidate", "--revision", "v1", "--format", "json"])
        == 2
    )
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    assert json.loads(out.out)["exit_code"] == 2
