"""Reviewed public contract. Only the grader supplies the validated answer."""

import json
import os

from driftguard_evals.sdk import Case, Result, Suite, Verdict


def reference(data):
    return Result(
        output=[data["sku"]] * data["quantity"],
        operations=["cart.add"] * data["quantity"],
    )


def candidate(data):
    return Result(**json.loads(os.environ["CART_RESULT"]))


def grade(case, result):
    correct = result.output == case.expected
    return Verdict(passed=correct, invariants={"exact_cart": correct})


suite = Suite(
    id="cart",
    cases=[Case(id="two", input={"sku": "A", "quantity": 2}, expected=["A", "A"])],
    evaluator=grade,
    evaluator_revision="public-cart-v1",
    required_invariants=("exact_cart",),
    require_operations=True,
)
