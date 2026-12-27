import tempfile
import unittest
from pathlib import Path

from nodepilot.runtime.budget import SQLiteLedger
from nodepilot.runtime.config import StopSettings, YamlConfigLoader
from nodepilot.runtime.contracts import Action, Outcome, Task
from nodepilot.runtime.coordinator import Coordinator
from nodepilot.runtime.policy import RuntimePolicy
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

    def test_coordinator_reads_ledger_history(self):
        config = YamlConfigLoader().load(str(Path(__file__).resolve().parents[1] / "runtime.yaml"))
        config = config.model_copy(update={"rollout": "enforce"})
        with tempfile.TemporaryDirectory() as tmp:
            ledger = SQLiteLedger(Path(tmp) / "ledger.db", config)
            policy = RuntimePolicy(config, ("get_comfyui_workflow",))
            coordinator = Coordinator(config, policy, ledger)
            task = Task(task_id="t", mode="standard", workflow_revision="r")

            def auto(key):
                return Action(action_id=key, tool="get_comfyui_workflow", origin="automatic")

            def settle(key, outcome):
                decision = coordinator.before(task, auto(key))
                self.assertEqual(decision.status, "allow")
                coordinator.after(task, auto(key), decision, outcome)

            settle("ok", Outcome(state="success"))
            decision = coordinator.before(task, auto("next"))
            self.assertEqual(decision.status, "allow")
            coordinator.after(task, auto("next"), decision, Outcome(state="success"))
            settle("goal", Outcome(state="success", goal_met=True))
            self.assertEqual(coordinator.before(task, auto("done")).reason, "goal_met")
            other = Task(task_id="u", mode="standard", workflow_revision="r")
            decision = coordinator.before(other, auto("pending"))
            self.assertEqual(decision.status, "allow")
            coordinator.after(other, auto("pending"), decision, Outcome(state="unknown"))
            self.assertEqual(coordinator.before(other, auto("wait")).reason, "reconcile_first")
