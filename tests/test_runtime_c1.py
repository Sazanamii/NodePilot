import unittest

from nodepilot.runtime.config import StopSettings
from nodepilot.runtime.contracts import Outcome, Task
from nodepilot.runtime.stopping import HistoryStopPolicy


class Stopping(unittest.TestCase):
    def test_outcomes(self):
        policy = HistoryStopPolicy(
            StopSettings(
                stop_on_success=True, stop_on_no_improvement=True, stop_on_repeated_error=True
            )
        )
        task = Task(task_id="t", mode="fine", workflow_revision="r")

        def status(*history):
            return policy.evaluate(task, history).status

        ok = Outcome(state="success")
        self.assertEqual(status(ok), "allow")
        self.assertEqual(status(ok.model_copy(update={"goal_met": True})), "stop")
        self.assertEqual(status(Outcome(state="unknown"), ok), "pending")
        self.assertEqual(status(Outcome(state="no_improvement")), "stop")
        bad = Outcome(state="failed", error_fingerprint="e", workflow_revision="r")
        self.assertEqual(status(bad, bad), "stop")
        for key in ("workflow_revision", "repair_fingerprint"):
            self.assertEqual(status(bad.model_copy(update={key: "other"}), bad), "allow")
