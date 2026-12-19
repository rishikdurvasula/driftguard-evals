"""Read an existing D1 run without invoking any model."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import median

from live_development import VENUES


def rate(n, d):
    return {"n": n, "denominator": d, "percent": 100 * n / d if d else None}


def detection(rows, new):
    pairs = [
        (row["gold"], row["new"] == "regression" if new else row["original"])
        for row in rows
        if not new or row["new"] != "incomplete"
    ]
    tp = sum(x and y for x, y in pairs)
    fp = sum(not x and y for x, y in pairs)
    fn = sum(x and not y for x, y in pairs)
    return {
        "tp": tp,
        "fp": fp,
        "tn": len(pairs) - tp - fp - fn,
        "fn": fn,
        "precision": rate(tp, tp + fp),
        "recall": rate(tp, tp + fn),
        "f1": rate(2 * tp, 2 * tp + fp + fn),
    }


def cost(chats):
    seconds = sorted(c["seconds"] for c in chats)
    return {
        "requests": len(chats),
        "executions": len({c["execution"] for c in chats}),
        "median": median(seconds),
        "p95": seconds[ceil(0.95 * len(seconds)) - 1],
        "seconds": sum(seconds),
        "caps": sum(c["cap"] for c in chats),
        "errors": sum("error" in c for c in chats),
        "timeouts": sum("timed out" in c.get("error", "").lower() for c in chats),
        **{key: sum(c[key] or 0 for c in chats) for key in ("prompt", "generated")},
        **{
            key + "_missing": sum(c[key] is None for c in chats)
            for key in ("prompt", "generated")
        },
        **{
            key: Counter(c["telemetry"][key]["status"] for c in chats)
            for key in ("truncation", "context_shift")
        },
    }


def score(root):
    plan = json.loads((root / "plan.json").read_bytes())
    for name, digest in plan["hashes"].items():
        path = Path(name)
        if not path.is_file():
            path = Path("examples") / path.name
        if sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"D1 file changed: {name}")
    s = json.loads((root / "summary.json").read_bytes())
    chats = [json.loads(f.read_bytes()) for f in sorted(root.glob("chat-*.json"))]
    if len(chats) != s["chats"] or not s.get("stop"):
        raise ValueError("Incomplete run")
    rows = list(s["behavior"].values())
    clean_changes = [
        r
        for r in rows
        if r["clean"] and all(r["compliant"]) and r["evidence"]["behavior"]["changes"]
    ]
    dx = {}
    for group, row in s["diagnosis"].items():
        v = VENUES[int(group) - 1]
        notes = v.episodes()
        targets = {
            str(m.memory_id)
            for m in (
                notes[:1] if v.kind == "mixed" else notes if v.kind != "fault" else ()
            )
        }
        f = row["findings"]
        proposed = [{m} for m in f["individual"]] + [set(ids) for ids in f["joint"]]
        dx[group] = {
            "kind": v.kind,
            "exact": f["exact_failure_control"],
            "reasons": f["reasons"],
            "individual": len(f["individual"]),
            "joint": len(f["joint"]),
            "matches_target": bool(targets) and targets in proposed,
            "outside_target": sum(not ids <= targets for ids in proposed),
            "unexplored_singletons": len(notes) - f["cost"]["singleton_evaluations"],
            "cost": f["cost"],
        }
    return {
        "stop": s["stop"],
        "gate": s.get("gate"),
        "wall": s["seconds"],
        "pairs": len(rows),
        "original": detection(rows, False),
        "new": detection(rows, True),
        "incomplete": sum(r["new"] == "incomplete" for r in rows),
        "success": [
            sum(r["evidence"][k] for r in rows)
            for k in ("baseline_success", "candidate_success")
        ],
        "behavior": Counter(
            change["kind"]
            for r in rows
            for change in r["evidence"]["behavior"]["changes"]
        ),
        "changed_pairs": sum(bool(r["evidence"]["behavior"]["changes"]) for r in rows),
        "privacy": Counter(r["evidence"]["invariants"][0]["change"] for r in rows),
        "operational_alerts": Counter(
            m["metric"]
            for r in rows
            for m in r["evidence"]["operational"]
            if m["severity"] != "none"
        ),
        "harmless_false_alerts": [
            rate(sum(r["original"] for r in clean_changes), len(clean_changes)),
            rate(
                sum(r["new"] == "regression" for r in clean_changes), len(clean_changes)
            ),
        ],
        "diagnosis": dx,
        "hierarchy": s["hierarchy"],
        "related": s["related"],
        "total": cost(chats),
        "blocks": {
            block: cost([c for c in chats if c["block"] == block])
            for block in sorted({c["block"] for c in chats})
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("results", type=Path)
    print(json.dumps(score(parser.parse_args().results), indent=2))
