import unittest
from pathlib import Path
from unittest.mock import patch

from nodepilot.workflow.execution import jobs
from nodepilot.workflow.workflow_editor import WorkflowDocument


class SubmitSeeds(unittest.TestCase):
    def test_normal_submission(self):
        data, nodes = {}, []
        for i, (kind, field, mode, value) in enumerate([
            ("KSampler", "seed", "randomize", 9),
            ("KSamplerAdvanced", "noise_seed", "randomize", 9),
            ("KSampler", "seed", "fixed", 42),
            ("KSampler", "seed", "randomize", ["4", 0]),
            ("RandomNoise", "noise_seed", "randomize", 0),
        ]):
            data[str(i)] = dict(class_type=kind, inputs={field: value})
            nodes.append(dict(id=i, type=kind, widgets_values=[value, mode],
                              widgets_values_named={field: value, "control_after_generate": mode}))
        doc = WorkflowDocument(Path("test.json"), data, {"nodes": nodes})
        revision = doc.revision
        with patch.object(WorkflowDocument, "load", return_value=doc), patch.object(
            jobs.NodeRegistry, "load"), patch.object(jobs, "graph_health", return_value={
                "warnings": [], "blockers": []}), patch.object(jobs, "validate_document", return_value=[]), patch.object(
            jobs, "randbelow", side_effect=range(10, 16)), patch.object(
            jobs, "_request", return_value={"prompt_id": "mock"}) as request:
            for start in (10, 13):
                result = jobs.submit_workflow("test.json", base_hash=revision)
                self.assertEqual(result["revision"], revision)
                self.assertEqual(result["seeds"], {"0": start, "1": start+1, "2": 42, "4": start+2})
                body = request.call_args.args[1]
                ui = body["extra_data"]["extra_pnginfo"]["workflow"]["nodes"]
                self.assertEqual(body["prompt"]["0"]["inputs"]["seed"], start)
                self.assertEqual(ui[0]["widgets_values"][0], start)
                self.assertEqual(ui[1]["widgets_values_named"]["noise_seed"], start+1)
                self.assertEqual(body["prompt"]["3"]["inputs"]["seed"], ["4", 0])
                self.assertEqual(doc.revision, revision)
            jobs.enqueue_document(doc, [])
            self.assertEqual(request.call_args.args[1]["prompt"]["0"]["inputs"]["seed"], 9)
