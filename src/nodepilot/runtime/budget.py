"""BudgetLedger interface. See docs/runtime.md for ownership and acceptance criteria."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from .config import RuntimeSettings
from .contracts import Action, Decision, Outcome, Settlement, Task


class BudgetLedger(Protocol):
    def reserve(self, task: Task, action: Action) -> Decision: ...

    def settle(self, reservation_id: str, outcome: Outcome) -> None: ...

    def remaining(self, task_id: str) -> dict[str, int]: ...


class SQLiteLedger:
    """One private database per trusted workspace. No lock spans external I/O."""

    def __init__(self, path: Path, settings: RuntimeSettings):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.settings = settings
        with self._transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS tasks(task TEXT PRIMARY KEY, mode TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS actions(
                task TEXT, action TEXT, fingerprint TEXT, reservation TEXT UNIQUE,
                planned TEXT, charged TEXT, final INTEGER DEFAULT 0, receipt TEXT,
                PRIMARY KEY(task, action))""")

    @contextmanager
    def _transaction(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def _remaining(self, db, task_id):
        row = db.execute("SELECT mode FROM tasks WHERE task=?", (task_id,)).fetchone()
        if not row:
            raise KeyError(task_id)
        left = {
            k.removeprefix("max_"): v
            for k, v in self.settings.modes[row["mode"]].model_dump().items()
        }
        for row in db.execute("SELECT charged FROM actions WHERE task=?", (task_id,)):
            for key, amount in json.loads(row["charged"]).items():
                left[key] = max(0, left[key] - amount)
        return left

    def remaining(self, task_id):
        with self._transaction() as db:
            return self._remaining(db, task_id)

    def reserve(self, task: Task, action: Action) -> Decision:
        payload = [task.workflow_revision, task.requested_images, action.model_dump()]
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        with self._transaction() as db:
            previous = db.execute(
                "SELECT * FROM actions WHERE task=? AND action=?", (task.task_id, action.action_id)
            ).fetchone()
            if previous:
                if previous["fingerprint"] != fingerprint:
                    return Decision(status="deny", reason="action_conflict")
                return Decision(
                    status="stop" if previous["final"] else "pending",
                    reason="already_recorded",
                    reservation_id=previous["reservation"],
                )
            db.execute(
                "INSERT INTO tasks VALUES (?,?) ON CONFLICT(task) DO UPDATE SET mode=excluded.mode",
                (task.task_id, task.mode),
            )
            left = self._remaining(db, task.task_id)
            for key, amount in action.cost.items():
                if amount > left[key]:
                    return Decision(status="deny", reason=f"exhausted:{key}")
            rid = uuid.uuid4().hex
            planned = json.dumps(action.cost, sort_keys=True)
            db.execute(
                """INSERT INTO actions(task,action,fingerprint,reservation,planned,charged)
                          VALUES (?,?,?,?,?,?)""",
                (task.task_id, action.action_id, fingerprint, rid, planned, planned),
            )
            return Decision(status="allow", reason="reserved", reservation_id=rid)

    def settle(self, reservation_id: str, outcome: Outcome) -> None:
        self._settle(reservation_id, outcome, None)

    def reconcile(self, reservation_id: str, receipt: Settlement) -> None:
        self._settle(reservation_id, receipt.outcome, receipt)

    def receipt(self, task_id: str, action_id: str) -> Settlement | None:
        with self._transaction() as db:
            row = db.execute(
                "SELECT receipt FROM actions WHERE task=? AND action=?", (task_id, action_id)
            ).fetchone()
            return Settlement.model_validate_json(row[0]) if row and row[0] else None

    def outcomes(self, task_id: str) -> tuple[Outcome, ...]:
        """Return recorded outcomes in reservation order; unresolved holds stay unknown."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT final, receipt FROM actions WHERE task=? ORDER BY rowid", (task_id,)
            ).fetchall()
        result = []
        for row in rows:
            if row["receipt"]:
                result.append(Settlement.model_validate_json(row["receipt"]).outcome)
            elif not row["final"]:
                result.append(Outcome(state="unknown"))
        return tuple(result)

    def reconcile_unknown(self, task_id: str, outcome: Outcome) -> int:
        """Confirm unknown holds for this task using matching terminal business IDs.

        Stored partial actuals are kept, unused holds are released, and conflicting
        business IDs never merge. Repeated confirmations are no-ops.
        """
        if outcome.state == "unknown" or not (
            outcome.prompt_ids or outcome.batch_id or outcome.job_id
        ):
            return 0
        confirmed = 0
        with self._transaction() as db:
            rows = db.execute(
                "SELECT reservation, receipt FROM actions WHERE task=? AND final=0",
                (task_id,),
            ).fetchall()
            for row in rows:
                if not row["receipt"]:
                    continue
                receipt = Settlement.model_validate_json(row["receipt"])
                old = receipt.outcome
                if old.state != "unknown":
                    continue
                merged = self._merge_unknown(old, outcome)
                if merged is None:
                    continue
                updated = receipt.model_copy(update={"outcome": merged})
                db.execute(
                    "UPDATE actions SET charged=?, final=1, receipt=? "
                    "WHERE reservation=? AND final=0",
                    (
                        json.dumps(updated.actual),
                        updated.model_dump_json(),
                        row["reservation"],
                    ),
                )
                confirmed += 1
        return confirmed

    @staticmethod
    def _merge_unknown(old: Outcome, new: Outcome) -> Outcome | None:
        if (old.batch_id and new.batch_id and old.batch_id != new.batch_id) or (
            old.job_id and new.job_id and old.job_id != new.job_id
        ):
            return None
        matches = (
            bool(old.batch_id and old.batch_id == new.batch_id)
            or bool(old.job_id and old.job_id == new.job_id)
            or bool(set(old.prompt_ids) & set(new.prompt_ids))
        )
        if not matches:
            return None
        return new.model_copy(
            update=dict(
                workflow_revision=new.workflow_revision or old.workflow_revision,
                repair_fingerprint=new.repair_fingerprint or old.repair_fingerprint,
                goal_met=new.goal_met or old.goal_met,
                error_fingerprint=new.error_fingerprint or old.error_fingerprint,
                batch_id=new.batch_id or old.batch_id,
                job_id=new.job_id or old.job_id,
                prompt_ids=tuple(dict.fromkeys((*old.prompt_ids, *new.prompt_ids))),
            )
        )

    def _settle(self, rid, outcome, receipt):
        with self._transaction() as db:
            row = db.execute("SELECT * FROM actions WHERE reservation=?", (rid,)).fetchone()
            if not row:
                raise KeyError(rid)
            planned = json.loads(row["planned"])
            if receipt is None:
                actual = {} if outcome.state == "unknown" else planned
                receipt = Settlement(outcome=outcome, actual=actual)
            if receipt.completed_images > receipt.submitted_images:
                raise ValueError("completed exceeds submitted")
            if any(n > planned.get(k, 0) for k, n in receipt.actual.items()):
                raise ValueError("cost exceeds reservation")
            if row["receipt"]:
                old = Settlement.model_validate_json(row["receipt"])
                if old == receipt:
                    return
                if row["final"]:
                    raise ValueError("already settled")
                if (
                    any(receipt.actual.get(k, 0) < n for k, n in old.actual.items())
                    or receipt.completed_images < old.completed_images
                    or receipt.submitted_images < old.submitted_images
                    or (old.outcome.batch_id and old.outcome.batch_id != outcome.batch_id)
                    or (old.outcome.job_id and old.outcome.job_id != outcome.job_id)
                    or not set(old.outcome.prompt_ids).issubset(outcome.prompt_ids)
                ):
                    raise ValueError("lost previously confirmed work")
            final = outcome.state != "unknown"
            db.execute(
                "UPDATE actions SET charged=?, final=?, receipt=? WHERE reservation=?",
                (
                    json.dumps(receipt.actual) if final else row["planned"],
                    final,
                    receipt.model_dump_json(),
                    rid,
                ),
            )
