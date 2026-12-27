"""Apply terminal evidence only within the owning task and transaction."""

import json

from ..contracts import Outcome, Settlement


def merge(receipt: Settlement, evidence: Outcome, planned: dict) -> Settlement | None:
    old = receipt.outcome
    known, reported = set(old.prompt_ids), set(evidence.prompt_ids)
    states = dict(receipt.terminal_prompts)
    if old.batch_id:
        # Even all known prompt IDs cannot exclude an untracked batch round.
        if evidence.batch_id != old.batch_id or not known.issubset(reported):
            return None
    elif old.job_id:
        if evidence.job_id != old.job_id:
            return None
    elif known and reported and reported.issubset(known) and not evidence.batch_id:
        for pid in reported:
            states.setdefault(pid, evidence.state)
        if not known.issubset(states):
            return receipt.model_copy(update={"terminal_prompts": states})
        results = set(states.values())
        state = next(iter(results)) if len(results) == 1 else "failed"
        evidence = evidence.model_copy(update={"state": state})
    else:
        return None

    if old.job_id != evidence.job_id or old.batch_id != evidence.batch_id:
        return None
    updated = old.model_copy(
        update={
            "state": evidence.state,
            "goal_met": evidence.goal_met or old.goal_met,
            "error_fingerprint": evidence.error_fingerprint or old.error_fingerprint,
            "prompt_ids": tuple(dict.fromkeys((*old.prompt_ids, *evidence.prompt_ids))),
        }
    )
    actual = dict(receipt.actual)
    if "variants" in planned:
        if len(updated.prompt_ids) > planned["variants"]:
            return None
        actual["variants"] = max(actual.get("variants", 0), len(updated.prompt_ids))
    return receipt.model_copy(
        update={"outcome": updated, "actual": actual, "terminal_prompts": states}
    )


def reconcile_unknown(db, task_id: str, evidence: Outcome) -> int:
    if evidence.state == "unknown":
        return 0
    rows = db.execute(
        "SELECT reservation, planned, receipt FROM actions WHERE task=? AND final=0 "
        "AND receipt IS NOT NULL",
        (task_id,),
    ).fetchall()
    count = 0
    for row in rows:
        old = Settlement.model_validate_json(row["receipt"])
        updated = merge(old, evidence, json.loads(row["planned"]))
        if not updated or updated == old:
            continue
        final = updated.outcome.state != "unknown"
        db.execute(
            "UPDATE actions SET charged=?, final=?, receipt=? WHERE reservation=? AND final=0",
            (
                json.dumps(updated.actual) if final else row["planned"],
                final,
                updated.model_dump_json(),
                row["reservation"],
            ),
        )
        count += int(final)
    return count
