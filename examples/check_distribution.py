"""Check release contents without installing optional dependencies."""

import argparse
import tarfile
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile


def check_distribution(directory: Path) -> None:
    (wheel,) = directory.glob("driftguard_evals-*.whl")
    (source,) = directory.glob("driftguard_evals-*.tar.gz")
    with ZipFile(wheel) as package:
        wheel_files = set(package.namelist())
        (metadata_name,) = (
            name for name in wheel_files if name.endswith(".dist-info/METADATA")
        )
        metadata = BytesParser().parsebytes(package.read(metadata_name))
        entry_points = package.read(
            metadata_name.replace("/METADATA", "/entry_points.txt")
        ).decode()
        required = {
            "driftguard_evals/sdk.py",
            "driftguard_evals/telemetry.py",
            "driftguard_evals/tracing/portable.py",
            "driftguard_evals/cart_example.py",
            "driftguard_evals/cli.py",
            "driftguard_evals/__main__.py",
            "driftguard_evals/trust/training.py",
        }
        assert metadata["Name"] == "driftguard-evals"
        assert not any(n.startswith("driftguard/") for n in wheel_files)
        assert required <= wheel_files
        assert metadata["License-Expression"] == "Apache-2.0"
        assert set(metadata.get_all("Provides-Extra")) == {
            "ml",
            "notebook",
            "yaml",
            "telemetry",
        }
        assert "driftguard = driftguard_evals:main" in entry_points
        assert any(name.endswith(".dist-info/licenses/LICENSE") for name in wheel_files)
        assert any(name.endswith(".dist-info/licenses/NOTICE") for name in wheel_files)
    with tarfile.open(source) as package:
        source_files = {
            name.split("/", 1)[-1] for name in package.getnames() if "/" in name
        }
        required_source = {
            "LICENSE",
            "NOTICE",
            "README.md",
            "SECURITY.md",
            "docs/README.md",
            "examples/cart_demo.sh",
            "uv.lock",
            "docs/verification_runbook.md",
            "examples/release_demo.ipynb",
            "examples/experiments/demo.json",
            "benchmarks/inventory/inventory_semantic.json",
        }
        assert required_source <= source_files, sorted(required_source - source_files)
    for name in wheel_files | source_files:
        parts = Path(name).parts
        assert not {
            "__pycache__",
            ".venv",
            ".driftguard",
            "private-traces",
            ".aws",
            ".codex",
            ".git",
            "artifacts",
            "secrets",
            "models",
        } & set(parts), name
        assert not name.endswith(
            (".pyc", ".sqlite", ".db", ".key", ".pem", ".pt", ".safetensors", ".gguf")
        ), name
        assert not any(
            piece == ".env" or piece.startswith(".env.") for piece in parts
        ), name


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    check_distribution(parser.parse_args().directory)
    print("Wheel and source distribution contents verified.")
