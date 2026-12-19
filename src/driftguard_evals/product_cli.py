"""Command surface for trusted local Python suites."""

import json
import os
import runpy
import sys
from contextlib import redirect_stderr, redirect_stdout
from importlib import metadata
from pathlib import Path
from tempfile import TemporaryFile

from driftguard_evals.callable_suite import Suite, baseline, test
from driftguard_evals.tracing.inspection import diff_traces, playback, render
from driftguard_evals.tracing.portable import load_trace

COMMANDS = {
    "export": "Preview recorded evidence or submit to a loopback OTLP receiver.",
    "replay": "Inspect a recorded trace without executing code.",
    "diff": "Compare two recorded executions.",
    "init": "Create a standalone shopping-cart suite.",
    "doctor": "Check the installed package and working directory.",
    "baseline": "Approve a reference from a trusted Python suite.",
    "test": "Check an agent against an approved reference.",
}


def register(commands):
    for name, help_text in COMMANDS.items():
        parser = commands.add_parser(name, help=help_text, description=help_text)
        parser.add_argument("--format", choices=("text", "json"), default="text")
        if name == "export":
            parser.add_argument("trace", type=Path)
            parser.add_argument(
                "--compare-to", type=Path, help="Reference portable trace"
            )
            parser.add_argument(
                "--endpoint", help="Explicit http://127.0.0.1:4318/v1/traces only"
            )
            continue
        if name in ("replay", "diff"):
            parser.add_argument("trace", type=Path)
            if name == "replay":
                parser.add_argument("--mode", required=True, choices=["playback"])
            else:
                parser.add_argument("candidate", type=Path)
            continue
        if name != "doctor":
            parser.add_argument(
                "--suite",
                type=Path,
                default=Path("suite.py"),
                help="Trusted Python file (default suite.py)",
            )
        if name in ("baseline", "test"):
            parser.add_argument(
                "--record-dir", type=Path, help="Write a new portable trace per case"
            )
            parser.add_argument(
                "--private-content",
                action="store_true",
                help="Save explicitly marked text separately under the private root",
            )
            parser.add_argument(
                "--agent", required=True, help="Function name in the suite"
            )
            parser.add_argument(
                "--revision", required=True, help="Public agent revision label"
            )
            parser.add_argument("--root", type=Path, default=Path(".driftguard"))
        if name == "baseline":
            parser.add_argument(
                "--approve",
                action="store_true",
                help="Explicitly approve this reference",
            )
            parser.add_argument(
                "--replace",
                metavar="DIGEST",
                help="Current full digest, required for replacement",
            )
            parser.add_argument(
                "--allow-failures",
                action="store_true",
                help="Accept known scored failures",
            )
        elif name == "test":
            parser.add_argument(
                "--expected-digest", help="Pin a trusted baseline digest"
            )


def doctor():
    owners = metadata.packages_distributions().get("driftguard_evals", [])
    scripts = list(metadata.entry_points(group="console_scripts", name="driftguard"))
    if (
        len(scripts) != 1
        or scripts[0].value != "driftguard_evals:main"
        or scripts[0].dist.name != "driftguard-evals"
    ):
        raise ValueError(
            "Unexpected driftguard CLI owner. Reinstall in a clean environment."
        )
    if owners != ["driftguard-evals"] and not (
        not owners
        and json.loads(
            metadata.distribution("driftguard-evals").read_text("direct_url.json")
            or "{}"
        )
        .get("dir_info", {})
        .get("editable")
        is True
    ):
        raise ValueError(
            "Conflicting or missing driftguard_evals namespace. Use a clean environment."
        )
    with TemporaryFile(dir=Path.cwd()):
        pass
    return f"OK driftguard-evals {metadata.version('driftguard-evals')} · Python {sys.version.split()[0]} · Pydantic {metadata.version('pydantic')} · writable directory"


def initialize(path):
    if path.suffix != ".py":
        raise ValueError("Choose a new .py file.")
    try:
        with path.open("x") as f:
            f.write(Path(__file__).with_name("cart_example.py").read_text())
    except FileExistsError:
        raise ValueError("Suite already exists. Choose another --suite path.") from None
    ignore = Path(".gitignore")
    if not ignore.exists() or ".driftguard/" not in ignore.read_text().splitlines():
        with ignore.open("a") as f:
            f.write("\n.driftguard/\n")
    return "Created cart suite. Run driftguard baseline --agent reference --revision v1 --approve"


def _load(path, name):
    if not path.is_file() or path.suffix != ".py":
        raise ValueError(
            "Missing Python suite. Run driftguard init or specify --suite."
        )
    sys.path.insert(0, str(path.resolve().parent))
    try:
        data = runpy.run_path(str(path))
    except (Exception, SystemExit):  # noqa: BLE001 - suppress private suite content
        raise ValueError(
            "Cannot load suite. Check imports, case IDs and configuration."
        ) from None
    finally:
        sys.path.pop(0)
    if (
        not isinstance(data.get("suite"), Suite)
        or name.startswith("_")
        or not callable(data.get(name))
    ):
        raise ValueError(
            "Expected a Suite named suite and a callable matching --agent."
        )
    return data["suite"], data[name]


def execute(args):
    if args.command == "export":
        from driftguard_evals.telemetry import export_trace, render_receipt

        receipt = export_trace(
            args.trace, compare_to=args.compare_to, endpoint=args.endpoint
        )
        print(
            json.dumps(receipt, sort_keys=True)
            if args.format == "json"
            else render_receipt(receipt)
        )
        return receipt["exit_code"]
    code = 0
    payload = {}
    try:
        if args.command in ("replay", "diff"):
            trace = load_trace(args.trace)
            payload = (
                playback(trace)
                if args.command == "replay"
                else diff_traces(trace, load_trace(args.candidate))
            )
            print(
                json.dumps(payload, sort_keys=True)
                if args.format == "json"
                else render(payload)
            )
            return payload["exit_code"]
        if args.command == "doctor":
            message = doctor()
        elif args.command == "init":
            message = initialize(args.suite)
        else:
            with (
                open(os.devnull, "w") as sink,
                redirect_stdout(sink),
                redirect_stderr(sink),
            ):
                suite, agent = _load(args.suite, args.agent)
                if args.command == "baseline":
                    digest = baseline(
                        suite,
                        agent,
                        revision=args.revision,
                        root=args.root,
                        record_dir=args.record_dir,
                        private_content=args.private_content,
                        approve=args.approve,
                        replace=args.replace,
                        allow_failures=args.allow_failures,
                    )
                    message = f"Approved {suite.id} baseline {digest}"
                    payload["baseline_digest"] = digest
                else:
                    report = test(
                        suite,
                        agent,
                        revision=args.revision,
                        root=args.root,
                        record_dir=args.record_dir,
                        private_content=args.private_content,
                        expected_digest=args.expected_digest,
                    )
                    message = report.text()
                    code = report.exit_code
                    payload = report.model_dump(mode="json")
    except ValueError as exc:
        message = (
            str(exc)
            if type(exc) is ValueError
            else "Invalid configuration. Check revision labels and suite fields."
        )
        code = 2
    except RuntimeError as exc:
        message = str(exc)
        code = 3
    except (OSError, metadata.PackageNotFoundError, SystemExit):
        message = (
            "Execution or storage unavailable. Check installation and permissions."
        )
        code = 3
    if args.format == "json":
        if "cases" not in payload:
            payload.update(message=message, exit_code=code)
        print(json.dumps(payload))
    else:
        print(message)
    return code
