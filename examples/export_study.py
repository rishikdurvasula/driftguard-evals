"""Render a verified experiment summary and available policy metrics as Markdown and SVG."""

import argparse
from html import escape
from pathlib import Path

from pydantic import TypeAdapter

from driftguard_evals.experiments.config import ResolvedManifest
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.sdk import ExperimentArchive, export_report
from driftguard_evals.trust.evaluation import PolicyEvaluation


def export_study(
    root: Path, run_id: str, output: Path, *, allow_scripted: bool = False
) -> None:
    summary = export_report(root, run_id)
    registry = WorkflowRegistry(root)
    stored = registry.read_step(run_id, "manifest")
    if stored is None:
        raise ValueError("The archived run has no resolved manifest.")
    manifest = ResolvedManifest.model_validate_json(stored[0])
    scripted = manifest.config.model.name == "scripted"
    if scripted and not allow_scripted:
        raise ValueError(
            "Scripted runs are engineering evidence. Pass --allow-scripted to export one explicitly."
        )
    label = "Scripted engineering fixture" if scripted else "Recorded local experiment"
    archive = ExperimentArchive(root / run_id / "archive")
    report = archive.recover(summary.experiment_id)
    if report is None:
        raise ValueError("The archived regression report is missing.")
    metrics_path = registry.read_step(run_id, "baselines")
    policies = (
        TypeAdapter(dict[str, PolicyEvaluation]).validate_json(metrics_path[0])
        if metrics_path
        else {}
    )
    evidence = report.aggregate.evidence
    table = [
        f"# {label} — {run_id}",
        "",
        f"Independent pairs: {evidence.independent_pairs} · statistical status: {evidence.status}",
        f"Task-success effect (baseline minus drifted): {summary.baseline_success - summary.drifted_success:+.1%}",
        f"Exact paired one-sided p-value: {evidence.p_value if evidence.p_value is not None else 'unavailable'}",
        f"Upper practical-loss bound: {evidence.upper_success_loss_bound if evidence.upper_success_loss_bound is not None else 'unavailable'}",
        "",
        "| Policy | Task success | New failures | Model calls | Mean latency (s) |",
        "|---|---:|---:|---:|---:|",
    ]
    table.extend(
        f"| {name} | {result.task_success_rate:.1%} | {result.newly_failed_tasks} | "
        f"{result.model_calls} | {result.mean_latency_seconds:.3f} |"
        for name, result in policies.items()
    )
    sizes = [
        ("Baseline", summary.baseline_success),
        ("Drifted", summary.drifted_success),
    ]
    sizes.extend((name, result.task_success_rate) for name, result in policies.items())
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{85 + 30 * len(sizes)}" role="img">',
        f"<title>{escape(label)} task success rates</title>",
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="24" y="30" font-size="18" font-family="sans-serif">{escape(label)} — task success</text>',
    ]
    for index, (name, rate) in enumerate(sizes):
        y = 54 + 30 * index
        svg.extend(
            (
                f'<text x="24" y="{y + 14}" font-family="sans-serif" font-size="13">{escape(name)}</text>',
                f'<rect x="250" y="{y}" width="400" height="18" fill="#edf2f7"/>',
                f'<rect x="250" y="{y}" width="{400 * rate:.2f}" height="18" fill="#205b8e"/>',
                f'<text x="670" y="{y + 14}" font-family="sans-serif" font-size="13">{rate:.1%}</text>',
            )
        )
    svg.append("</svg>")
    output.mkdir(parents=True, exist_ok=False)
    (output / "results.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    (output / "success.svg").write_text("\n".join(svg) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("output", type=Path)
    parser.add_argument("--root", type=Path, default=Path("artifacts"))
    parser.add_argument("--allow-scripted", action="store_true")
    args = parser.parse_args()
    export_study(
        args.root, args.run_id, args.output, allow_scripted=args.allow_scripted
    )
