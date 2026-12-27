import multiprocessing
import tempfile
import unittest
from pathlib import Path

from nodepilot.runtime.budget import SQLiteLedger
from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.contracts import Action, Outcome, Settlement, Task


def ledger(path):
    config = Path(__file__).resolve().parents[1] / "runtime.yaml"
    return SQLiteLedger(path, YamlConfigLoader().load(str(config)))


task = Task(task_id="task", mode="quick")


def action(key, **cost):
    return Action(action_id=key, tool="plan", origin="automatic", cost=cost)


def compete(path, key, barrier, queue):
    db = ledger(path)
    barrier.wait(10)
    queue.put(db.reserve(task, action(key, llm_decisions=1)).status)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "ledger.db"
        self.db = ledger(self.path)

    def test_race(self):
        barrier, queue = multiprocessing.Barrier(2), multiprocessing.Queue()
        jobs = [
            multiprocessing.Process(target=compete, args=(self.path, key, barrier, queue))
            for key in ("a", "b")
        ]
        for job in jobs:
            job.start()
        for job in jobs:
            job.join(15)
            self.assertEqual(job.exitcode, 0)
        self.assertEqual(sorted(queue.get(timeout=2) for _ in jobs), ["allow", "deny"])

    def test_restart(self):
        a = action("x", llm_decisions=1)
        rid = self.db.reserve(task, a).reservation_id
        self.db.settle(rid, Outcome(state="unknown", prompt_ids=("p",)))
        db = ledger(self.path)
        self.assertEqual(db.reserve(task, a).status, "pending")
        self.assertEqual(db.remaining("task")["llm_decisions"], 0)
        self.assertEqual(db.receipt("task", "x").outcome.prompt_ids, ("p",))
        for _ in range(2):
            db.settle(rid, Outcome(state="failed", prompt_ids=("p",)))
        self.assertEqual(db.reserve(task, a).status, "stop")
        self.assertEqual(db.remaining("task")["llm_decisions"], 0)
        self.assertEqual(db.reserve(task, action("x")).status, "deny")

    def test_partial(self):
        t = task.model_copy(update={"mode": "fine"})
        a = action("a", vision_reviews=2, variants=3)
        self.assertEqual(self.db.reserve(t, a).status, "deny")
        self.assertEqual(self.db.remaining("task")["vision_reviews"], 4)
        rid = self.db.reserve(t, action("b", vision_reviews=3)).reservation_id
        self.db.reconcile(
            rid, Settlement(outcome=Outcome(state="failed"), actual={"vision_reviews": 1})
        )
        self.assertEqual(self.db.remaining("task")["vision_reviews"], 3)

    def test_auto_reconcile(self):
        t = task.model_copy(update={"mode": "experiment"})
        rid = self.db.reserve(t, action("exp", variants=4, vision_reviews=2)).reservation_id
        self.db.reconcile(
            rid,
            Settlement(
                outcome=Outcome(state="unknown", batch_id="b"),
                actual={"variants": 1, "vision_reviews": 2},
            ),
        )
        self.assertEqual(self.db.remaining("task")["variants"], 4)
        self.assertEqual(self.db.reconcile_unknown("task", Outcome(state="unknown", batch_id="b")), 0)
        self.assertEqual(self.db.reconcile_unknown("other", Outcome(state="success", batch_id="b")), 0)
        self.assertEqual(self.db.reconcile_unknown("task", Outcome(state="success", batch_id="c")), 0)
        self.assertEqual(self.db.reconcile_unknown("task", Outcome(state="success", job_id="j")), 0)
        outcome = Outcome(state="success", batch_id="b", prompt_ids=("p",))
        self.assertEqual(self.db.reconcile_unknown("task", outcome), 1)
        self.assertEqual(self.db.reconcile_unknown("task", outcome), 0)
        self.assertEqual(self.db.remaining("task")["variants"], 7)
        self.assertEqual(self.db.remaining("task")["vision_reviews"], 6)
        receipt = self.db.receipt("task", "exp")
        self.assertEqual(receipt.outcome.state, "success")
        self.assertEqual(receipt.outcome.prompt_ids, ("p",))
        self.assertEqual(receipt.actual, {"variants": 1, "vision_reviews": 2})
        self.assertEqual(self.db.reserve(t, action("exp", variants=4, vision_reviews=2)).status, "stop")
        solo = self.db.reserve(t, action("solo", llm_decisions=1)).reservation_id
        self.db.settle(solo, Outcome(state="unknown"))
        self.assertEqual(self.db.reconcile_unknown("task", outcome), 0)
        self.assertEqual(self.db.receipt("task", "solo").outcome.state, "unknown")

    def test_batch_needs_full_confirmation(self):
        t = task.model_copy(update={"mode": "experiment"})
        rid = self.db.reserve(t, action("batch", variants=6)).reservation_id
        self.db.reconcile(rid, Settlement(
            outcome=Outcome(state="unknown", batch_id="b", prompt_ids=("1", "2")),
            actual={"variants": 2}))
        for batch in (None, "b"):
            evidence = Outcome(state="success", prompt_ids=("1",), batch_id=batch)
            self.assertEqual(self.db.reconcile_unknown("task", evidence), 0)
            self.assertEqual(self.db.remaining("task")["variants"], 2)
        evidence = Outcome(state="success", prompt_ids=("1","2","3"), batch_id="b")
        self.assertEqual(self.db.reconcile_unknown("task", evidence), 1)
        self.assertEqual(self.db.remaining("task")["variants"], 5)

    def test_multiple_prompts_survive_restart(self):
        rid = self.db.reserve(task, action("mixed", llm_decisions=1)).reservation_id
        self.db.settle(rid, Outcome(state="unknown", prompt_ids=("1","2")))
        first = Outcome(state="failed", prompt_ids=("1",))
        self.assertEqual(self.db.reconcile_unknown("task", first), 0)
        db = ledger(self.path)
        self.assertEqual(db.remaining("task")["llm_decisions"], 0)
        self.assertEqual(db.reconcile_unknown("task", Outcome(state="success", prompt_ids=("2",))), 1)
        self.assertEqual(db.receipt("task", "mixed").outcome.state, "failed")
