import unittest

from nodepilot.supervisor import review_workflow_result as review


class SupervisorTest(unittest.TestCase):
    def test_mixed_validation_errors(self):
        report = review("workflow_editor", {"valid": False, "errors": [
            {"node_id": "5", "field": "seed", "code": "pending_seed"},
            {"node_id": "5", "field": "cfg", "code": "above_maximum"},
        ]})
        seed, cfg = report["findings"]
        self.assertEqual(seed["recovery"]["strategy"], "rule")
        self.assertEqual(cfg["recovery"]["target"], "parameter_agent")
        self.assertEqual(cfg["node_id"], "5")

    def test_result_states(self):
        for result, expected in [
            ({"state": "success"}, "passed"),
            ({"state": "pending"}, "waiting"),
            ({"submitted": True}, "waiting"),
            ({"success": True, "valid": False}, "needs_review"),
            ({}, "manual"),
        ]:
            self.assertEqual(review("execution", result)["status"], expected)

    def test_training_failure(self):
        result = {"state": "error", "job_id": "abc", "log_tail": "training failed"}
        report = review("lora_training", result)
        self.assertEqual(report["context"]["job_id"], "abc")
        self.assertEqual(report["findings"][0]["recovery"]["target"], "training_agent")
        with self.assertRaises(ValueError):
            review("lora_training", result, -1)
