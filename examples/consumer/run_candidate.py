"""Unprivileged runner only. The entire output of this job is untrusted."""

import base64
import json
import os
import resource
import subprocess
import sys
import tempfile
from pathlib import Path

from contract import parse_answer


def run(script: Path) -> str:
    # Copy only source bytes. No candidate filenames cross the job boundary.
    if script.is_symlink() or not script.is_file() or script.stat().st_size > 65536:
        raise ValueError
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryFile() as out:
        target = Path(tmp) / "answer.py"
        target.write_bytes(script.read_bytes())

        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE, (8193, 8193))

        subprocess.run(
            # The file limit also covers interpreter cache writes. Never generate truncated .pyc files.
            [sys.executable, "-I", "-B", str(target)],
            cwd=tmp,
            env={},
            input=b'{"sku":"A","quantity":2}',
            stdout=out,
            stderr=subprocess.DEVNULL,
            preexec_fn=limits,
            timeout=10,
            check=True,
        )
        out.seek(0)
        data = out.read(8193)
        if not 0 < len(data) <= 8192:
            raise ValueError
        # Never copy arbitrary stdout into a workflow command or output.
        public = json.dumps(parse_answer(data), sort_keys=True).encode("ascii")
        return base64.b64encode(public).decode("ascii")


if __name__ == "__main__":
    try:
        payload = run(Path(sys.argv[1]))
        prefix = ".".join(
            os.environ[k] for k in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "HEAD_SHA")
        )
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"answer={prefix}.{payload}", file=output)
    except (ValueError, RecursionError, OSError, subprocess.SubprocessError):
        sys.exit(3)
