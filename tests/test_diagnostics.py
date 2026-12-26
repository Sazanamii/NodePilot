import unittest
from unittest.mock import patch
from uuid import uuid4

from nodepilot.supervisor import review_workflow_result
from nodepilot.workflow.execution import get_job
from nodepilot.workflow.execution.diagnostics import submission_errors


class DiagnosticsTest(unittest.TestCase):
    def test_interrupted_history_is_manual(self):
        key = str(uuid4())
        status = dict(status_str="error", messages=[["execution_interrupted", {"node_id": "9"}]])
        with patch("nodepilot.workflow.execution.jobs._request", return_value={key: dict(status=status)}):
            job = get_job(key)
        self.assertEqual(job["state"], "interrupted")
        self.assertEqual(review_workflow_result("execution", job)["status"], "manual")

    def test_link_and_parameter_errors(self):
        issues = submission_errors(dict(node_errors={"3": dict(errors=[
            dict(type="return_type_mismatch", extra_info=dict(input_name="clip")),
            dict(type="value_bigger_than_max", extra_info=dict(input_name="steps"))])}))
        review = review_workflow_result("execution", dict(errors=issues))
        self.assertEqual([(i["field"], i["category"]) for i in review["findings"]],
                         [("clip", "connections"), ("steps", "parameters")])
