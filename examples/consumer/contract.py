"""Public cart answer contract. Validate independently at both job boundaries."""

import json


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def parse_answer(raw: bytes) -> dict:
    if len(raw) > 8192:
        raise ValueError
    obj = json.loads(raw.decode("utf8"), object_pairs_hook=unique)
    if type(obj) is not dict or set(obj) not in ({"output"}, {"output", "operations"}):
        raise ValueError
    for key, item in (("output", "A"), ("operations", "cart.add")):
        values = obj.get(key)
        if key == "operations" and values is None:
            continue
        if (
            type(values) is not list
            or len(values) > 16
            or any(x != item for x in values)
        ):
            raise ValueError
    return obj
