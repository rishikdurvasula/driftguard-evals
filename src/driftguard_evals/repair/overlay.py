"""Context-only overlays with an append-only activation and rollback journal."""

import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from driftguard_evals.memory.records import MemoryContext
from driftguard_evals.memory.retrieval import render_memory_context
from driftguard_evals.repair.records import RepairCandidate, RepairReport
from driftguard_evals.schemas import DriftGuardModel


class ActiveRepair(DriftGuardModel):
    repair_id: UUID
    candidate: RepairCandidate


def apply_overlay(
    context: MemoryContext | None,
    candidate: RepairCandidate,
    behavior_version: str,
) -> MemoryContext | None:
    if context is None:
        return None
    edits = {
        edit.original.memory_id: edit
        for edit in candidate.edits
        if edit.behavior_version is None or edit.behavior_version == behavior_version
    }
    episodes = []
    for episode in context.episodes:
        edit = edits.get(episode.memory_id)
        if edit is None or edit.original != episode:
            episodes.append(episode)
        elif edit.replacement is not None:
            episodes.append(edit.replacement)
    ordered = tuple(episodes)
    if ordered == context.episodes:
        return context
    return MemoryContext(
        policy=context.policy,
        episodes=ordered,
        embedding_settings=context.embedding_settings,
        rendered_context=render_memory_context(ordered),
    )


class OverlayJournal:
    """Persist one active overlay per journal and retain its complete event history."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS repair_events (
                    id INTEGER PRIMARY KEY,
                    action TEXT NOT NULL,
                    previous TEXT,
                    current TEXT,
                    reverses INTEGER UNIQUE REFERENCES repair_events(id)
                )
            """)

    def current(self) -> ActiveRepair | None:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute(
                "SELECT current FROM repair_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return ActiveRepair.model_validate_json(row[0]) if row and row[0] else None

    def activate(self, report: RepairReport) -> ActiveRepair:
        if report.decision != "accepted":
            raise ValueError("Only an accepted repair report can be activated.")
        candidate = next(
            (
                item
                for item in report.candidates
                if item.candidate_id == report.selected_candidate_id
            ),
            None,
        )
        if candidate is None:
            raise ValueError("Accepted report has no selected candidate.")
        active = ActiveRepair(repair_id=report.repair_id, candidate=candidate)
        self._change("activate", active)
        return active

    def deactivate(self) -> None:
        self._change("deactivate", None)

    def rollback(self) -> ActiveRepair | None:
        return self._change("rollback", None)

    def _change(self, action: str, active: ActiveRepair | None) -> ActiveRepair | None:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT current FROM repair_events ORDER BY id DESC LIMIT 1"
            ).fetchone()
            previous = row[0] if row else None
            current = active.model_dump_json() if active else None
            reverses = None
            if action == "rollback":
                row = db.execute("""
                    SELECT id, previous FROM repair_events
                    WHERE action != 'rollback' AND id NOT IN (
                        SELECT reverses FROM repair_events WHERE reverses IS NOT NULL
                    ) ORDER BY id DESC LIMIT 1
                """).fetchone()
                if row is None:
                    return (
                        ActiveRepair.model_validate_json(previous) if previous else None
                    )
                reverses, current = row
            db.execute(
                "INSERT INTO repair_events (action, previous, current, reverses) VALUES (?, ?, ?, ?)",
                (action, previous, current, reverses),
            )
        return ActiveRepair.model_validate_json(current) if current else None

    def apply(
        self, context: MemoryContext | None, behavior_version: str
    ) -> MemoryContext | None:
        active = self.current()
        return (
            apply_overlay(context, active.candidate, behavior_version)
            if active
            else context
        )
