"""Explicit, offline maintainer operation for a NEW public fixture directory."""

import argparse
import hashlib
from pathlib import Path

from driftguard_evals.sdk import baseline

PUBLIC_KEY = hashlib.sha256(b"driftguard/public/cart/v1").digest()


def approve(root: Path) -> str:
    from cart.suite import reference, suite

    folder = root / "baselines/cart"
    folder.mkdir(parents=True, exist_ok=False)
    key = folder / "comparison.key"
    key.write_bytes(PUBLIC_KEY)
    try:
        return baseline(
            suite, reference, revision="reference-v1", approve=True, root=root
        )
    finally:
        key.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--approve", action="store_true", required=True)
    parser.add_argument("root", type=Path)
    print(approve(parser.parse_args().root))
