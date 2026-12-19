"""Edit this suite and replace the two functions with your own agents."""

from driftguard_evals.sdk import Case, Result, Suite, Verdict


def cart(data, quantity):
    items = []
    calls = []
    for _ in range(quantity):
        items.append(data["sku"])
        calls.append("cart.add")
    return Result(output=items, operations=calls)


def reference(data):
    return cart(data, data["quantity"])


def candidate(data):
    return cart(data, 1)


def grade(case, result):
    return Verdict(passed=result.output == case.expected)


suite = Suite(
    id="cart",
    cases=[Case(id="two", input={"sku": "A", "quantity": 2}, expected=["A", "A"])],
    evaluator=grade,
    evaluator_revision="cart-v1",
    require_operations=True,
)
