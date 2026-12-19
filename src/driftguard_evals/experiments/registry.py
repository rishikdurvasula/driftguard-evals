"""Local workflow journal and verified atomic JSON step checkpoints."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeVar

from pydantic import TypeAdapter

T = TypeVar("T")


class WorkflowRegistry:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS steps (
                    run_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    sha256 TEXT NOT NULL,
                    PRIMARY KEY (run_id, name)
                );
            """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.root / "workflow.sqlite")) as db, db:
            yield db

    @contextmanager
    def session(self, run_id: str, fingerprint: str) -> Iterator[Path]:
        path = self.root / run_id
        path.mkdir(exist_ok=True)
        with closing(sqlite3.connect(path / "lease.sqlite", timeout=0)) as lease:
            try:
                lease.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                raise ValueError(f"Run {run_id!r} is already in progress.") from exc
            with self.connection() as db:
                row = db.execute(
                    "SELECT fingerprint FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if row and row[0] != fingerprint:
                    raise ValueError(
                        "Run ID already exists with different configuration or input artifacts."
                    )
                db.execute(
                    "INSERT INTO runs VALUES (?, ?, 'running', NULL) "
                    "ON CONFLICT (run_id) DO UPDATE SET status='running', error=NULL",
                    (run_id, fingerprint),
                )
            try:
                yield path
            except Exception as exc:
                self._status(run_id, "failed", str(exc))
                raise
            else:
                self._status(run_id, "completed", None)

    def _status(self, run_id: str, status: str, error: str | None) -> None:
        with self.connection() as db:
            db.execute(
                "UPDATE runs SET status=?, error=? WHERE run_id=?",
                (status, error, run_id),
            )

    def status(self, run_id: str) -> str | None:
        with self.connection() as db:
            row = db.execute(
                "SELECT status FROM runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return row[0] if row else None

    def completed_steps(self, run_id: str) -> tuple[str, ...]:
        with self.connection() as db:
            rows = db.execute(
                "SELECT name FROM steps WHERE run_id=? ORDER BY name", (run_id,)
            ).fetchall()
        return tuple(row[0] for row in rows)

    def read_step(self, run_id: str, name: str) -> tuple[bytes, str] | None:
        path = self.root / run_id / f"{name}.json"
        with self.connection() as db:
            row = db.execute(
                "SELECT sha256 FROM steps WHERE run_id=? AND name=?", (run_id, name)
            ).fetchone()
        if not path.exists():
            if row:
                raise ValueError(f"Indexed artifact {name!r} is missing.")
            return None
        envelope = json.loads(path.read_bytes())
        content = envelope["payload"].encode("utf-8")
        checksum = sha256(content).hexdigest()
        if envelope["sha256"] != checksum or (row and row[0] != checksum):
            raise ValueError(f"Step artifact {name!r} failed its integrity check.")
        return content, checksum

    def step(
        self, run_id: str, name: str, schema: TypeAdapter[T], execute: Callable[[], T]
    ) -> T:
        existing = self.read_step(run_id, name)
        if existing is None:
            result = execute()
            serialized = schema.dump_json(result)
            checksum = sha256(serialized).hexdigest()
            directory = self.root / run_id
            with TemporaryDirectory(dir=directory) as temporary:
                staged = Path(temporary) / "step.json"
                staged.write_text(
                    json.dumps(
                        {
                            "sha256": checksum,
                            "payload": serialized.decode("utf-8"),
                        }
                    ),
                    encoding="utf-8",
                )
                staged.replace(directory / f"{name}.json")
        else:
            serialized, checksum = existing
            result = schema.validate_json(serialized)
        with self.connection() as db:
            db.execute(
                "INSERT OR IGNORE INTO steps VALUES (?,?,?)", (run_id, name, checksum)
            )
        return result
