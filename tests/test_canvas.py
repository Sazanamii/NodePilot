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

    def test_sampler_repair_uses_local_limits_and_preserves_valid_fields(self):
        from nodepilot.supervisor.repair import repair_workflow

        schema = json.loads(self.schema.read_text())
        required = schema["KSampler"]["input"]["required"]
        required.update(scheduler=[["beta", "normal"]], cfg=["FLOAT", {"default": 6.5}],
                        denoise=["FLOAT", {"default": 0.7}])
        self.schema.write_text(json.dumps(schema))
        self.edit([dict(op="add_node", node_id="1", class_type="KSampler",
                        inputs=dict(steps=35, seed=0, scheduler="beta", cfg=6.5, denoise=0.7))],
                  create=True)
        required["steps"][1].update(min=1, max=24)
        required["scheduler"] = [["normal", "simple"]]
        required["denoise"][1].update(min=0, max=0.66)
        self.schema.write_text(json.dumps(schema))
        args = dict(workflow_path=str(self.path), object_info_path=str(self.schema))
        report = repair_workflow(**args)
        self.assertEqual(report["status"], "blocked")
        options = [item["choice"] for item in report["parameter_options"]]
        self.assertEqual({(c["field"], c["value"]) for c in options},
                         {("steps", 20), ("steps", 24), ("scheduler", "normal"),
                          ("scheduler", "simple"), ("denoise", 0.65), ("denoise", 0.35)})
        args.update(base_hash=report["revision"], apply=True)
        for field, value in [("steps", 25), ("steps", 24.0), ("seed", 1), ("cfg", 6.0)]:
            with self.assertRaises(WorkflowError):
                repair_workflow(**args, choices=[dict(node_id="1", field=field, value=value)])
        selected = [c for c in options if c["value"] in (24, "normal", 0.65)]
        with self.assertRaises(WorkflowError):
            repair_workflow(**args, choices=selected * 2)
        saved = repair_workflow(**args, choices=selected)
        doc = WorkflowDocument.load(saved["output_path"])
        self.assertEqual(doc.data["1"]["inputs"], dict(steps=24, scheduler="normal",
                                                       denoise=0.65, cfg=6.5, seed=0))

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
