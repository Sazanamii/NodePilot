"""BudgetLedger interface. See docs/runtime.md for ownership and acceptance criteria."""

import hashlib
import json
import math
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Protocol

from ..config import RuntimeSettings
from ..contracts import Action, Decision, Outcome, Settlement, Task
from .reconciliation import reconcile_unknown


class BudgetLedger(Protocol):
    def reserve(self, task: Task, action: Action) -> Decision: ...

    def settle(self, reservation_id: str, outcome: Outcome) -> None: ...

    def remaining(self, task_id: str) -> dict[str, int]: ...

    def outcomes(self, task_id: str, *, exclude: str | None = None) -> tuple[Outcome, ...]: ...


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
            if "parent" not in {row[1] for row in db.execute("PRAGMA table_info(actions)")}:
                db.execute("ALTER TABLE actions ADD COLUMN parent TEXT")
                # Older adapters derived child IDs from the parent's action key.
                db.execute("""UPDATE actions AS child SET parent=(
                    SELECT reservation FROM actions AS root WHERE root.task=child.task
                    AND root.action=substr(child.action,1,instr(child.action,':')) || 'execute')
                    WHERE child.action GLOB '*:sample-[0-9]*'""")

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
        payload = [
            task.workflow_revision,
            task.requested_images,
            action.model_dump(exclude={"parent_reservation"}),
        ]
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
            if (
                action.parent_reservation
                and not db.execute(
                    "SELECT 1 FROM actions WHERE task=? AND reservation=? AND final=0",
                    (task.task_id, action.parent_reservation),
                ).fetchone()
            ):
                return Decision(status="deny", reason="inactive_parent")
            rid = uuid.uuid4().hex
            planned = json.dumps(action.cost, sort_keys=True)
            db.execute(
                """INSERT INTO actions(task,action,fingerprint,reservation,planned,charged,parent)
                          VALUES (?,?,?,?,?,?,?)""",
                (
                    task.task_id,
                    action.action_id,
                    fingerprint,
                    rid,
                    planned,
                    planned,
                    action.parent_reservation,
                ),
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

    def outcomes(self, task_id: str, *, exclude: str | None = None) -> tuple[Outcome, ...]:
        """Return logical outcomes. Completed nested sampling is accounted by its parent."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT final, receipt FROM actions WHERE task=? AND reservation IS NOT ? "
                "AND (final=0 OR parent IS NULL) "
                "ORDER BY rowid",
                (task_id, exclude),
            ).fetchall()
        result = []
        for row in rows:
            if row["receipt"]:
                result.append(Settlement.model_validate_json(row["receipt"]).outcome)
            elif not row["final"]:
                result.append(Outcome(state="unknown"))
        return tuple(result)

    def reconcile_unknown(self, task_id: str, outcome: Outcome) -> int:
        with self._transaction() as db:
            return reconcile_unknown(db, task_id, outcome)

    def confirm_timing(self, task_id, evidence, execution_ms=None, gpu_seconds=None):
        """Replace an estimate once, only for the entire matching external execution."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT reservation, receipt, planned FROM actions "
                "WHERE task=? AND final=1 AND receipt IS NOT NULL",
                (task_id,),
            ).fetchall()
            for row in rows:
                receipt = Settlement.model_validate_json(row["receipt"])
                old = receipt.outcome
                if old.batch_id or evidence.batch_id:
                    if (
                        not old.batch_id
                        or old.batch_id != evidence.batch_id
                        or not set(old.prompt_ids).issubset(evidence.prompt_ids)
                    ):
                        continue
                elif old.job_id or evidence.job_id:
                    if not old.job_id or old.job_id != evidence.job_id:
                        continue
                elif not old.prompt_ids or set(old.prompt_ids) != set(evidence.prompt_ids):
                    continue
                values = receipt.model_dump()
                if receipt.execution_ms is None:
                    values["execution_ms"] = execution_ms
                if (
                    receipt.gpu_seconds is None
                    and gpu_seconds is not None
                    and "gpu_seconds" in json.loads(row["planned"])
                ):
                    values["gpu_seconds"] = gpu_seconds
                    # Record overruns honestly; subsequent work sees zero remaining credit.
                    values["actual"]["gpu_seconds"] = math.ceil(gpu_seconds)
                updated = Settlement.model_validate(values)
                if updated != receipt:
                    db.execute(
                        "UPDATE actions SET charged=?, receipt=? WHERE reservation=?",
                        (json.dumps(updated.actual), updated.model_dump_json(), row["reservation"]),
                    )
                return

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
