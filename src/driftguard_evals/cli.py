"""Local command line for the reproducible DriftGuard workflow."""

import argparse
import sqlite3
import sys
from pathlib import Path

from driftguard_evals import product_cli
from driftguard_evals.experiments.registry import WorkflowRegistry
from driftguard_evals.sdk import (
    assemble_dataset,
    builtin_registry,
    export_report,
    load_manifest,
    run_workflow,
    train_trust_policy,
)
from driftguard_evals.trust.records import TrustDataset
from driftguard_evals.trust.training import TrainingConfig

_COMMANDS = {
    "benchmark": ("regress", "Run matched baseline and drifted benchmarks."),
    "detect": ("regress", "Detect regressions in matched trials."),
    "diagnose": ("diagnose", "Replay and diagnose recorded regressions."),
    "repair": ("repair", "Generate and validate reversible repairs."),
    "dataset": ("dataset", "Build and optionally export a grouped trust dataset."),
    "baselines": ("baselines", "Run available baseline and policy comparisons."),
    "evaluate": ("baselines", "Evaluate a validation or locked final manifest."),
    "run": ("baselines", "Run the entire configured experiment workflow."),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="driftguard", description="Local agent regression experiments."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    product_cli.register(commands)
    for name, (_, help_text) in _COMMANDS.items():
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.add_argument("manifest", type=Path)
        command.add_argument("--root", type=Path, default=Path("artifacts"))
        if name == "dataset":
            command.add_argument(
                "--output",
                type=Path,
                help="Write a standalone training dataset JSON file.",
            )
    report = commands.add_parser("report", help="Export a saved experiment summary.")
    report.add_argument("run_id")
    report.add_argument("--root", type=Path, default=Path("artifacts"))
    report.add_argument(
        "--stage",
        choices=("regress", "diagnose", "repair", "dataset", "baselines"),
        default="baselines",
    )
    report.add_argument("--format", choices=("json", "text"), default="text")
    assemble = commands.add_parser(
        "assemble", help="Combine published research runs into a grouped dataset."
    )
    assemble.add_argument("output", type=Path)
    assemble.add_argument("runs", nargs="+")
    assemble.add_argument("--root", type=Path, default=Path("artifacts"))
    assemble.add_argument("--embedder", choices=("token_fixture", "ollama"))
    assemble.add_argument("--seed", type=int, default=42)
    train = commands.add_parser(
        "train", help="Train a trust policy with optional PyTorch."
    )
    train.add_argument("dataset", type=Path)
    train.add_argument("output", type=Path)
    train.add_argument("--config", type=Path)
    commands.add_parser(
        "final-evaluation-code-hash", help="Print the installed evaluator code hash."
    )
    final = commands.add_parser(
        "final-evaluation", help="Run frozen final evaluation protocol v1."
    )
    final.add_argument("bundle", type=Path)
    final.add_argument("--seal-sha256", required=True)
    final.add_argument("--output", type=Path, required=True)
    mode = final.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scripted", action="store_true")
    mode.add_argument("--authorize-live", action="store_true")
    final.add_argument("--scripted-budget", type=int)
    final.add_argument(
        "--server-log", type=Path, help="Log of the dedicated loopback Ollama server."
    )
    args = parser.parse_args(argv)
    if args.command in product_cli.COMMANDS:
        return product_cli.execute(args)
    try:
        if args.command == "final-evaluation-code-hash":
            from driftguard_evals.final_eval.inputs import code_digest

            print(code_digest())
        elif args.command == "final-evaluation":
            from driftguard_evals.final_eval.run import run_final

            if args.scripted_budget is not None and not args.scripted:
                raise ValueError(
                    "A budget override is only allowed for synthetic inputs."
                )
            run_final(
                args.bundle,
                args.seal_sha256,
                args.output,
                scripted=args.scripted,
                server_log=args.server_log,
                budget_attempts=900
                if args.scripted_budget is None
                else args.scripted_budget,
            )
            print(f"Scorecard saved to {args.output / 'scorecard.json'}.")
        elif args.command == "report":
            summary = export_report(args.root, args.run_id, stage=args.stage)
            print(
                summary.model_dump_json(indent=2)
                if args.format == "json"
                else summary.text()
            )
        elif args.command == "assemble":
            embedder = (
                builtin_registry().embedders[args.embedder]({})
                if args.embedder
                else None
            )
            dataset = assemble_dataset(
                args.root, args.runs, embedder=embedder, seed=args.seed
            )
            with args.output.open("x", encoding="utf-8") as target:
                target.write(dataset.model_dump_json())
            print(f"Grouped dataset saved to {args.output}.")
        elif args.command == "train":
            config = (
                TrainingConfig.model_validate_json(args.config.read_bytes())
                if args.config
                else None
            )
            train_trust_policy(
                TrustDataset.model_validate_json(args.dataset.read_bytes()),
                args.output,
                config,
            )
            print(f"Training artifacts saved to {args.output}.")
        else:
            manifest = load_manifest(args.manifest)
            if args.command == "evaluate" and (
                manifest.config.mode not in {"validation", "final"}
                or not manifest.config.baselines
            ):
                raise ValueError(
                    "Evaluation needs a validation or final manifest with baselines enabled."
                )
            stage = _COMMANDS[args.command][0]
            summary = run_workflow(
                manifest,
                args.root,
                builtin_registry(),
                input_directory=args.manifest.parent,
                until=stage,
            )
            output = getattr(args, "output", None)
            if output is not None:
                saved = WorkflowRegistry(args.root).read_step(summary.run_id, "dataset")
                if saved is None:
                    raise ValueError(
                        "No dataset was produced. Enable diagnosis and repair and supply a failing trial."
                    )
                with output.open("xb") as stream:
                    stream.write(saved[0])
            print(summary.text())
    except ImportError as exc:
        print(
            f"driftguard: optional dependency unavailable ({exc}). See the deferred setup commands.",
            file=sys.stderr,
        )
        return 2
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as exc:
        print(f"driftguard: {exc}", file=sys.stderr)
        return 1
    return 0
