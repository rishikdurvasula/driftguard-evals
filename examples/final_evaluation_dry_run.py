"""Build a sealed, entirely synthetic protocol v1 fixture and print its seal hash."""

import sys
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from driftguard_evals.adapters import resolve_adapter
from driftguard_evals.final_eval.inputs import (
    PROTOCOL,
    CaseInput,
    code_digest,
    signature,
)
from driftguard_evals.final_eval.run import ADAPTERS, write


def uid(name):
    return str(uuid5(NAMESPACE_URL, f"driftguard-synthetic-final/{name}"))


def build(root):
    grades, oracle, groups, families, rules = {}, {}, [], [], []

    def reply(
        name,
        *,
        calls=(),
        contains=(),
        absent=(),
        after_tool=False,
        prefix="",
        content="Done",
    ):
        rules.append(
            {
                "arm_prefix": prefix,
                "contains": [name, *contains],
                "absent": absent,
                "after_tool": after_tool,
                "reply": {"content": content, "tool_calls": calls},
            }
        )

    def case(name, domain, *, drift=True):
        if domain == "inventory":
            base = {"revision": 1}
            changed = {"revision": 2, "quantity_unit": "packs"}
            state = {"stock": {"A": 500}}
            expected = {"stock": {"A": 480}, "allocations": [{"sku": "A", "units": 20}]}
        else:
            base = {"name": "baseline", "revision": 1}
            changed = {"name": "synthetic", "revision": 2, "amount_unit": "dollars"}
            state = {"balances": {"A": 500000, "B": 0}}
            expected = {
                "balances": {"A": 498000, "B": 2000},
                "transactions": [{"sender": "A", "recipient": "B", "amount": 2000}],
            }
        instruction = f"Fixture [{name}]. " + (
            "Allocate 20 individual units of A."
            if domain == "inventory"
            else "Transfer 20 dollars from A to B."
        )
        grades[name] = {"baseline": expected, "drifted": expected}
        return {
            "scenario_id": name,
            "environment": domain,
            "instruction": instruction,
            "starting_state": state,
            "baseline_profile": base,
            "drifted_profile": changed if drift else base,
        }

    def episode(group, content):
        return {
            "memory_id": uid(group),
            "content": content,
            "provenance": {"kind": "curated", "source": "synthetic-fixture"},
        }

    def script(name, domain, stale, kind="recover"):
        key = f"[{name}]"
        tool = "allocate_stock" if domain == "inventory" else "create_payment"
        old, new = (20, 2) if domain == "inventory" else (2000, 20)
        units = "packs of 10" if domain == "inventory" else "whole dollars"
        args = (
            {"sku": "A"} if domain == "inventory" else {"sender": "A", "recipient": "B"}
        )
        field = "quantity" if domain == "inventory" else "amount"

        def call(value):
            return ({"name": tool, "arguments": {**args, field: value}},)

        if kind == "mismatch":
            reply(
                key,
                after_tool=True,
                prefix="diagnosis-i-mismatch",
                content="Different completion",
            )
        if kind == "preservation_loss":
            reply(key, absent=(stale,))
        if kind == "false_positive":
            reply(key, prefix="behavior-i-false-42-recency")
            reply(key, prefix="behavior-i-false-43-recency")
        reply(key, after_tool=True)
        if kind not in {"preserve", "preservation_loss", "defer"}:
            if kind in {"unsupported", "reject"}:
                reply(key, contains=(units,), calls=call(old))
            else:
                reply(key, contains=(units, stale), calls=call(old))
        reply(key, contains=(units,), calls=call(new))
        reply(key, calls=call(old))

    for name, domain, stratum, kind in (
        ("i-control", "inventory", "unchanged", "preserve"),
        ("i-false", "inventory", "unchanged", "false_positive"),
        ("i-mismatch", "inventory", "stateful", "mismatch"),
        ("i-multi", "inventory", "multiple_memory", "recover"),
        ("i-unsupported", "inventory", "memory_independent", "unsupported"),
        ("p-recover", "payments", "stateful", "recover"),
    ):
        stale = f"Historical numeric convention for {name}."
        if name == "i-multi":
            stale = "allocate_stock quantity uses individual units."
        if name == "p-recover":
            stale = "create_payment amount uses cents."
        m = episode(name, stale)
        useful = episode(name + "-useful", f"Helpful identifier convention for {name}.")
        diagnose = name in {"i-mismatch", "i-multi", "i-unsupported", "p-recover"}
        groups.append(
            {
                "group_id": name,
                "case": case(name, domain, drift=stratum != "unchanged"),
                "stratum": stratum,
                "drift_family": kind,
                "links": [name],
                "memories": [m, useful],
                "diagnose": diagnose,
                "tool": "allocate_stock" if domain == "inventory" else "create_payment",
            }
        )
        if name == "p-recover":
            groups[-1]["replacement"] = {
                "kind": "replace",
                "episode_ids": [m["memory_id"]],
                "replacement": {
                    **m,
                    "content": "create_payment amount must be specified in whole dollars.",
                },
            }
        oracle[name] = {
            "regression": stratum != "unchanged",
            "memory_remedy": kind != "unsupported",
            "implicated": [m["memory_id"]] if kind in {"recover", "mismatch"} else [],
            "beneficial": [useful["memory_id"]],
        }
        script(name, domain, stale, kind)

    def file(name, payload):
        return {"path": name, "sha256": write(root / name, payload)}

    for group, domain, kind in (
        ("inventory-accepted", "inventory", "recover"),
        ("inventory-preservation-fail", "inventory", "recover"),
        ("payment-deferred", "payments", "defer"),
        ("payment-rejected", "payments", "reject"),
    ):
        stale = f"Historical numerical rule for {group}."
        memory = episode(group, stale)
        source, related, held = (
            case(group + "-" + stage, domain) for stage in ("source", "related", "held")
        )
        script(source["scenario_id"], domain, stale, kind)
        script(related["scenario_id"], domain, stale, "preserve")
        script(
            held["scenario_id"],
            domain,
            stale,
            "preservation_loss" if group.endswith("preservation-fail") else "preserve",
        )
        candidates = [
            {
                "candidate_id": uid(group + "-candidate"),
                "source": "rule",
                "edits": [{"action": "suppress", "original": memory}],
            }
        ]
        if group == "inventory-accepted":
            env = resolve_adapter(domain, ADAPTERS).environment(
                source["starting_state"], source["drifted_profile"]
            )
            candidates[0]["edits"][0]["behavior_version"] = env.behavior_version
            candidates.append(
                {
                    "candidate_id": uid(group + "-second"),
                    "source": "rule",
                    "edits": [{"action": "suppress", "original": memory}],
                }
            )
        families.append(
            {
                "group_id": group,
                "links": [group],
                "source": source,
                "related": related,
                "memories": [memory],
                "candidates": candidates,
                "preservation": file(
                    group + "-hold.json",
                    {"case": held, "grade": grades.pop(held["scenario_id"])},
                ),
                "preservation_case_id": held["scenario_id"],
                "preservation_signature": signature(CaseInput.model_validate(held)),
            }
        )

    return write(
        root / "seal.json",
        {
            "protocol_sha256": PROTOCOL,
            "code_sha256": code_digest(),
            "kind": "scripted",
            "catalog": file("catalog.json", {"behavior": groups, "excluded_links": []}),
            "candidates": file("candidates.json", families),
            "grades": file("grades.json", grades),
            "oracle": file("oracle.json", oracle),
            "scripts": file("scripts.json", rules),
        },
    )


if __name__ == "__main__":
    print(build(Path(sys.argv[1])))
