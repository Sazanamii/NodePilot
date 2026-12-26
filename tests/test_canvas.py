import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from nodepilot.workflow.execution import submit_workflow
from nodepilot.workflow.workflow_editor import WorkflowDocument, WorkflowError, apply_workflow_patch


class CanvasTest(unittest.TestCase):
    def setUp(self):
        folder = Path("build", uuid4().hex).resolve()
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        self.path = folder / "canvas.json"
        self.schema = folder / "schema.json"
        self.schema.write_text(json.dumps({
            name: {"input": {"required": {
                field: ["INT", {"default": 0, "control_after_generate": True}],
                "steps": ["INT", {"default": 20}]}}, "output": ["LATENT"]}
            for name, field in (("KSampler", "seed"), ("KSamplerAdvanced", "noise_seed"))
        }))

    def edit(self, operations, **options):
        return apply_workflow_patch(self.path, operations, object_info_path=self.schema, **options)

    def test_repair_pending_only_and_guard_output(self):
        from nodepilot.supervisor.repair import repair_workflow

        self.edit([
            dict(op="add_node", node_id="1", class_type="KSamplerAdvanced"),
            dict(op="add_node", node_id="2", class_type="KSampler", inputs={"seed": 0}),
        ], create=True, draft=True)
        args = dict(workflow_path=str(self.path), object_info_path=str(self.schema), apply=True)
        with self.assertRaises(WorkflowError):
            repair_workflow(**args, base_hash="stale")
        self.assertEqual(repair_workflow(**args, retry_count=3)["review"]["status"], "manual")
        saved = repair_workflow(**args, seed=123)
        doc = WorkflowDocument.load(saved["output_path"])
        self.assertEqual(doc.data["1"]["inputs"]["noise_seed"], 123)
        self.assertEqual(doc.data["2"]["inputs"]["seed"], 0)
        self.assertFalse(doc.pending())
        with self.assertRaises(WorkflowError):
            repair_workflow(**args, seed=456)
        self.assertEqual(WorkflowDocument.load(saved["output_path"]).revision, doc.revision)

    def test_pending_and_manual_edits(self):
        operations = [
            dict(op="add_node", node_id="1", class_type="KSampler", pos=[25, 75]),
            dict(op="add_node", node_id="2", class_type="KSamplerAdvanced"),
            dict(op="add_node", node_id="3", class_type="KSampler", inputs={"seed": 0}),
        ]
        draft = self.edit(operations, create=True, draft=True)
        self.assertEqual(draft["pending_seeds"], [("1", "seed"), ("2", "noise_seed")])
        raw = json.loads(self.path.read_text())
        self.assertEqual(raw["nodes"][0]["widgets_values"], [0, "fixed", 20])
        self.assertNotEqual(raw["nodes"][0]["pos"], raw["nodes"][1]["pos"])
        with patch("nodepilot.workflow.execution.jobs._request") as request:
            self.assertFalse(submit_workflow(self.path, object_info_path=self.schema)["submitted"])
            request.assert_not_called()
        raw["nodes"][0]["pos"] = [90, 100]
        raw["groups"] = [{"title": "manual"}]
        self.path.write_text(json.dumps(raw))
        with self.assertRaises(WorkflowError):
            self.edit([dict(op="set_seeds", seed=42)], base_hash=draft["revision"])
        with patch("nodepilot.workflow.workflow_editor.patch.secrets.randbelow", return_value=4321):
            result = self.edit([dict(op="set_seeds", seed="random")])
        doc = WorkflowDocument.load(result["output_path"])
        self.assertEqual(doc.revision, result["revision"])
        self.assertEqual(doc.canvas["groups"], raw["groups"])
        self.assertEqual(doc.nodes()["1"]["pos"], [90, 100])
        self.assertEqual(doc.nodes()["1"]["widgets_values"], [4321, "fixed", 20])
        self.assertEqual(doc.nodes()["2"]["widgets_values_named"]["noise_seed"], 4321)
        self.assertEqual(doc.nodes()["3"]["widgets_values"][0], 0)
        self.assertFalse(doc.pending())

    def test_explicit_zero_and_reject_api(self):
        self.edit([dict(op="add_node", node_id="1", class_type="KSampler")],
                  create=True, draft=True)
        result = self.edit([dict(op="set_seeds", seed=0)])
        self.assertTrue(result["valid"])
        self.assertFalse(WorkflowDocument.load(result["output_path"]).pending())
        self.path.write_text('{"1":{"class_type":"KSampler","inputs":{}}}')
        with self.assertRaises(WorkflowError):
            WorkflowDocument.load(self.path)
