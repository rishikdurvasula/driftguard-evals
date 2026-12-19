"""Persistent episode corpora and derived embedding caches."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import UUID

from driftguard_evals.memory.records import MemoryEpisode

_SCHEMA = """
CREATE TABLE IF NOT EXISTS episodes (
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id TEXT UNIQUE NOT NULL,
    content TEXT NOT NULL,
    record TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS embeddings (
    memory_id TEXT NOT NULL REFERENCES episodes(memory_id) ON DELETE CASCADE,
    settings TEXT NOT NULL,
    vector TEXT NOT NULL,
    PRIMARY KEY (memory_id, settings)
);
"""


class MemoryStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path).resolve()
        with self._connection() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def clone(self, destination: Path) -> "MemoryStore":
        """Create an isolated SQLite copy at a path that does not yet exist."""
        destination = Path(destination).absolute()
        destination.touch(exist_ok=False)
        try:
            with (
                self._connection() as source,
                closing(sqlite3.connect(destination)) as target,
            ):
                source.backup(target)
            return MemoryStore(destination)
        except (sqlite3.Error, OSError):
            destination.unlink(missing_ok=True)
            raise

    def add(self, episode: MemoryEpisode) -> None:
        """Insert an episode. An existing ID is a conflict."""
        with self._connection() as db:
            db.execute(
                "INSERT INTO episodes (memory_id, content, record) VALUES (?, ?, ?)",
                (str(episode.memory_id), episode.content, episode.model_dump_json()),
            )

    def get(self, memory_id: UUID) -> MemoryEpisode | None:
        with self._connection() as db:
            row = db.execute(
                "SELECT record FROM episodes WHERE memory_id = ?", (str(memory_id),)
            ).fetchone()
        return MemoryEpisode.model_validate_json(row[0]) if row else None

    def list(self, *, limit: int | None = None) -> tuple[MemoryEpisode, ...]:
        """Return episodes in newest insertion order."""
        with self._connection() as db:
            rows = db.execute(
                "SELECT record FROM episodes ORDER BY ordinal DESC LIMIT ?",
                (limit if limit is not None else -1,),
            ).fetchall()
        return tuple(MemoryEpisode.model_validate_json(row[0]) for row in rows)

    def replace(self, episode: MemoryEpisode) -> None:
        """Replace an existing episode in its original position."""
        memory_id = str(episode.memory_id)
        with self._connection() as db:
            # A content replacement invalidates all cached model variants.
            db.execute(
                """
                DELETE FROM embeddings WHERE memory_id IN (
                    SELECT memory_id FROM episodes WHERE memory_id = ? AND content != ?
                )
                """,
                (memory_id, episode.content),
            )
            updated = db.execute(
                "UPDATE episodes SET content = ?, record = ? WHERE memory_id = ?",
                (episode.content, episode.model_dump_json(), memory_id),
            )
            if not updated.rowcount:
                raise KeyError(episode.memory_id)

    def remove(self, memory_id: UUID) -> bool:
        with self._connection() as db:
            return bool(
                db.execute(
                    "DELETE FROM episodes WHERE memory_id = ?", (str(memory_id),)
                ).rowcount
            )

    def cached_embedding(
        self, episode: MemoryEpisode, settings: str
    ) -> tuple[float, ...] | None:
        with self._connection() as db:
            row = db.execute(
                """
                SELECT vector FROM embeddings JOIN episodes USING (memory_id)
                WHERE memory_id = ? AND content = ? AND settings = ?
                """,
                (str(episode.memory_id), episode.content, settings),
            ).fetchone()
        return tuple(json.loads(row[0])) if row else None

    def cache_embedding(
        self, episode: MemoryEpisode, settings: str, vector: tuple[float, ...]
    ) -> None:
        # Avoid a stale write if the episode changed while the provider ran.
        with self._connection() as db:
            db.execute(
                """
                INSERT OR REPLACE INTO embeddings (memory_id, settings, vector)
                SELECT memory_id, ?, ? FROM episodes WHERE memory_id = ? AND content = ?
                """,
                (
                    settings,
                    json.dumps(vector, allow_nan=False),
                    str(episode.memory_id),
                    episode.content,
                ),
            )
