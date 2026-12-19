"""Deliberate regression for the two-item case."""

import json
import sys

case = json.load(sys.stdin)
print(json.dumps({"output": [case["sku"]], "operations": ["cart.add"]}))
