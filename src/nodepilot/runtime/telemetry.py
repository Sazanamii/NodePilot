"""Telemetry interface. See docs/runtime.md for ownership and acceptance criteria."""

import hashlib
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Protocol

from .config import TelemetrySettings
from .contracts import Event


class Telemetry(Protocol):
    def record(self, event: Event) -> None: ...

    def summarize(self, task_id: str) -> dict: ...


def _key(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class SQLiteTelemetry:
    """Aggregate numeric measurements only. Keep independent from the ledger."""

    def __init__(self, path: Path, settings: TelemetrySettings, clock=time.time):
        self.path = path
        self.settings = settings
        self.clock = clock

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("""CREATE TABLE IF NOT EXISTS events(
            task TEXT, action TEXT, stamp REAL, elapsed INTEGER, input INTEGER, output INTEGER,
            hit INTEGER, tokens INTEGER, failed INTEGER, llm INTEGER, images INTEGER,
            ordered INTEGER, extra INTEGER, accepted INTEGER, PRIMARY KEY(task,action))""")
        db.execute("BEGIN IMMEDIATE")
        if "would_block" not in {row[1] for row in db.execute("PRAGMA table_info(events)")}:
            db.execute("ALTER TABLE events ADD COLUMN would_block INTEGER NOT NULL DEFAULT 0")
        db.execute(
            "DELETE FROM events WHERE stamp <= ?",
            (self.clock() - self.settings.retention_days * 86400,),
        )
        return db

    def record(self, event: Event) -> None:
        if not self.settings.enabled:
            return
        with closing(self._open()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    _key(event.task_id),
                    _key(event.action_id),
                    self.clock(),
                    event.elapsed_ms,
                    event.input_chars,
                    event.output_chars,
                    event.cache_hit,
                    event.client_tokens,
                    event.state == "failed",
                    event.llm_decisions,
                    event.vision_reviews,
                    event.requested_images,
                    event.extra_images,
                    event.accepted,
                    event.would_block,
                ),
            )

    def feedback(self, task_id: str, action_id: str, accepted: bool) -> bool:
        if not self.settings.enabled:
            return False
        with closing(self._open()) as db, db:
            cursor = db.execute(
                "UPDATE events SET accepted=? WHERE task=? AND action=?",
                (accepted, _key(task_id), _key(action_id)),
            )
            return cursor.rowcount > 0

    def summarize(self, task_id: str) -> dict:
        if not self.settings.enabled:
            return {"enabled": False}
        with closing(self._open()) as db, db:
            db.row_factory = sqlite3.Row
            return dict(
                db.execute(
                    """SELECT count(*) calls, total(elapsed) elapsed_ms,
                total(input) input_chars, total(output) output_chars, total(hit) cache_hits, total(would_block) would_block,
                CASE WHEN count(tokens)=count(*) THEN sum(tokens) END client_tokens,
                total(failed) failures, total(llm) llm_decisions, total(images) vision_reviews,
                total(ordered) requested_images, total(extra) extra_images,
                count(accepted) feedback_count, sum(accepted) accepted
                FROM events WHERE task=?""",
                    (_key(task_id),),
                ).fetchone()
            )
