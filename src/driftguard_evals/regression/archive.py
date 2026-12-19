"""JSON trial artifacts with an SQLite index for completed experiments."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory
from uuid import UUID

from pydantic import TypeAdapter

from driftguard_evals.memory.records import MemoryEpisode, RetrievalPolicy
from driftguard_evals.regression.reports import (
    ExperimentReport,
    Severity,
    TrialArtifact,
    summarize_trial,
)
from driftguard_evals.tracing.snapshots import canonical_json, state_fingerprint

_SCHEMA = """
CREATE TABLE IF NOT EXISTS experiments (
    experiment_id TEXT PRIMARY KEY,
    policy TEXT NOT NULL,
    severity TEXT NOT NULL,
    report TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS experiment_filters ON experiments (policy, severity);
CREATE TABLE IF NOT EXISTS trials (
    trial_id TEXT PRIMARY KEY,
    experiment_id TEXT NOT NULL REFERENCES experiments(experiment_id),
    task_id TEXT NOT NULL,
    trace_path TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS task_trials ON trials (task_id, experiment_id);
"""


class ExperimentArchive:
    def __init__(self, directory: Path) -> None:
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        with self._connection() as db:
            db.executescript(_SCHEMA)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.directory / "index.sqlite")) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            yield db

    def save(
        self,
        report: ExperimentReport,
        artifacts: tuple[TrialArtifact, ...],
        seed_episodes: tuple[MemoryEpisode, ...],
    ) -> None:
        expected = {
            trial.trial_id: trial
            for pair in report.pairs
            for trial in (pair.baseline, pair.drifted)
        }
        if len(expected) != 2 * len(report.pairs) or len(artifacts) != len(expected):
            raise ValueError("Expected one unique artifact per trial.")
        corpus = {
            "episodes": [episode.model_dump(mode="json") for episode in seed_episodes]
        }
        if state_fingerprint(corpus) != report.seed_corpus_fingerprint:
            raise ValueError("Seed corpus does not match the report fingerprint.")
        experiment_id = str(report.experiment_id)
        final = self.directory / experiment_id
        with TemporaryDirectory(dir=self.directory) as temporary:
            staged = Path(temporary) / experiment_id
            staged.mkdir()
            (staged / "seed-corpus.json").write_text(
                canonical_json(corpus),
                encoding="utf-8",
            )
            for artifact in artifacts:
                trial = artifact.trial
                recorded = summarize_trial(
                    artifact.trace,
                    experiment_id=report.experiment_id,
                    trial_id=trial.trial_id,
                    repetition=trial.repetition,
                    seed=trial.seed,
                    arm=trial.arm,
                    latency_seconds=trial.latency_seconds,
                )
                if expected.pop(trial.trial_id, None) != trial or recorded != trial:
                    raise ValueError("Trial artifact does not match the report.")
                (staged / f"{trial.trial_id}.json").write_text(
                    artifact.model_dump_json(), encoding="utf-8"
                )

            (staged / "report.json").write_text(
                report.model_dump_json(), encoding="utf-8"
            )
            (staged / "integrity.json").write_text(
                json.dumps(
                    {
                        path.name: sha256(path.read_bytes()).hexdigest()
                        for path in staged.iterdir()
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )

            installed = False
            try:
                with self._connection() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if final.exists():
                        raise FileExistsError(final)
                    self._index(db, report)
                    staged.rename(final)
                    installed = True
            except (OSError, sqlite3.Error):
                if installed:
                    rmtree(final)
                raise

    @staticmethod
    def _index(db: sqlite3.Connection, report: ExperimentReport) -> None:
        experiment_id = str(report.experiment_id)
        db.execute(
            "INSERT INTO experiments VALUES (?, ?, ?, ?)",
            (
                experiment_id,
                report.settings.retrieval.policy,
                report.severity,
                report.model_dump_json(),
            ),
        )
        db.executemany(
            "INSERT INTO trials VALUES (?, ?, ?, ?)",
            (
                (str(trial.trial_id), experiment_id, trial.task_id, trial.trace_path)
                for pair in report.pairs
                for trial in (pair.baseline, pair.drifted)
            ),
        )

    @staticmethod
    def _read(path: Path) -> bytes:
        data = path.read_bytes()
        seal = path.parent / "integrity.json"
        if seal.exists():
            hashes = json.loads(seal.read_bytes())
            if hashes.get(path.name) != sha256(data).hexdigest():
                raise ValueError(f"Artifact integrity check failed for {path.name}.")
        return data

    def recover(self, experiment_id: UUID) -> ExperimentReport | None:
        """Recover the index if an atomic artifact rename preceded an interrupted commit."""
        folder = self.directory / str(experiment_id)
        report = self.get_report(experiment_id)
        if not folder.exists() and report is None:
            return None
        if report is None and not (folder / "integrity.json").is_file():
            raise ValueError("Interrupted legacy archive has no integrity manifest.")
        if (folder / "report.json").exists():
            file_report = ExperimentReport.model_validate_json(
                self._read(folder / "report.json")
            )
            if file_report.experiment_id != experiment_id or (
                report is not None and report != file_report
            ):
                raise ValueError("Archived report and index disagree.")
            report = file_report
        if report is None:
            raise ValueError("Published experiment has no recoverable report.")
        seed = json.loads(self._read(folder / "seed-corpus.json"))
        if state_fingerprint(seed) != report.seed_corpus_fingerprint:
            raise ValueError("Published corpus and report disagree.")
        for pair in report.pairs:
            for trial in (pair.baseline, pair.drifted):
                stored = TrialArtifact.model_validate_json(
                    self._read(folder / f"{trial.trial_id}.json")
                )
                if stored.trial != trial:
                    raise ValueError("Published trial and report disagree.")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM experiments WHERE experiment_id = ?",
                (str(experiment_id),),
            ).fetchone():
                self._index(db, report)
        return report

    def get_report(self, experiment_id: UUID) -> ExperimentReport | None:
        with self._connection() as db:
            row = db.execute(
                "SELECT report FROM experiments WHERE experiment_id = ?",
                (str(experiment_id),),
            ).fetchone()
        return ExperimentReport.model_validate_json(row[0]) if row else None

    def load_seed_corpus(self, experiment_id: UUID) -> tuple[MemoryEpisode, ...]:
        report = self.get_report(experiment_id)
        if report is None:
            raise KeyError(experiment_id)
        corpus_path = self.directory / str(experiment_id) / "seed-corpus.json"
        adapter = TypeAdapter(dict[str, tuple[MemoryEpisode, ...]])
        episodes = adapter.validate_json(self._read(corpus_path))["episodes"]
        if (
            state_fingerprint(
                {"episodes": [episode.model_dump(mode="json") for episode in episodes]}
            )
            != report.seed_corpus_fingerprint
        ):
            raise ValueError(
                "Archived seed corpus fingerprint differs from the report."
            )
        return episodes

    def search(
        self,
        *,
        task_id: str | None = None,
        policy: RetrievalPolicy | None = None,
        severity: Severity | None = None,
    ) -> tuple[ExperimentReport, ...]:
        filters = []
        parameters = []
        if task_id is not None:
            filters.append(
                "experiment_id IN (SELECT experiment_id FROM trials WHERE task_id = ?)"
            )
            parameters.append(task_id)
        if policy is not None:
            filters.append("policy = ?")
            parameters.append(policy)
        if severity is not None:
            filters.append("severity = ?")
            parameters.append(severity)
        query = "SELECT report FROM experiments"
        if filters:
            query += " WHERE " + " AND ".join(filters)
        with self._connection() as db:
            rows = db.execute(query + " ORDER BY rowid", parameters).fetchall()
        return tuple(ExperimentReport.model_validate_json(row[0]) for row in rows)

    def load_trace(self, trial_id: UUID) -> TrialArtifact | None:
        with self._connection() as db:
            row = db.execute(
                "SELECT trace_path FROM trials WHERE trial_id = ?", (str(trial_id),)
            ).fetchone()
        return (
            TrialArtifact.model_validate_json(self._read(self.directory / row[0]))
            if row
            else None
        )
