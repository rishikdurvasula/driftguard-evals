"""Passing public example. Run as a standalone script."""

import json
import sys

case = json.load(sys.stdin)
items = [case["sku"]] * case["quantity"]
print(json.dumps({"output": items, "operations": ["cart.add"] * len(items)}))
