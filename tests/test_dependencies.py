import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from nodepilot.workflow.dependencies import lock_comfyui_dependencies, verify_comfyui_dependencies
from nodepilot.workflow.workflow_editor import WorkflowError, apply_workflow_patch


class DependencyTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("build", uuid4().hex).resolve()
        self.weight = self.root / "models/checkpoints/portrait.safetensors"
        self.weight.parent.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.weight.write_bytes(b"old")
        (self.root / "comfyui_version.py").write_text('__version__ = "0.37.0"')
        self.schema = self.root / "schema.json"
        self.path = self.root / "portrait.json"
        self.info = {"CheckpointLoaderSimple": dict(
            python_module="nodes", output=["MODEL"], output_node=False,
            input=dict(required=dict(ckpt_name=[["portrait.safetensors"]]))),
            "PreviewTest": dict(python_module="custom_nodes.test", output=[], output_node=True,
                                input=dict(required=dict(model=["MODEL"], text=["STRING"])))}
        self.schema.write_text(json.dumps(self.info))
        self.plugin = dict(name="test", version="1.0", enabled=True)
        env = dict(comfyui_root=str(self.root), plugins=[self.plugin], snapshot_state="reused")
        mock = patch("nodepilot.workflow.dependencies.inventory.query_comfyui_info", return_value=env)
        self.query = mock.start()
        self.addCleanup(mock.stop)
        self.args = dict(workflow_path=str(self.path), root=str(self.root), object_info_path=str(self.schema))
        result = apply_workflow_patch(self.path, [
            dict(op="add_node", node_id="1", class_type="CheckpointLoaderSimple"),
            dict(op="add_node", node_id="2", class_type="PreviewTest",
                 inputs=dict(model=["1", 0], text="private prompt"))],
            create=True, object_info_path=self.schema)
        self.assertTrue(result["success"], result)

    def test_portable_and_changed(self):
        data = lock_comfyui_dependencies(**self.args, hash_files=True)
        contents = Path(data["lock_path"]).read_text()
        self.assertNotIn("private prompt", contents)
        self.assertNotIn(self.root.name, contents)
        self.assertEqual(verify_comfyui_dependencies(**self.args)["status"], "match")
        self.weight.write_bytes(b"new")
        self.plugin.update(version="2.0")
        self.info["PreviewTest"]["output"] = ["IMAGE"]
        self.schema.write_text(json.dumps(self.info))
        check = verify_comfyui_dependencies(**self.args)
        self.assertEqual(check["status"], "changed")
        self.assertEqual({e["code"] for e in check["differences"]},
                         {"sha256_changed", "version_changed", "ports_changed"})
        with self.assertRaises(WorkflowError):
            lock_comfyui_dependencies(**self.args)

    def test_unverified_and_missing(self):
        lock_comfyui_dependencies(**self.args)
        self.assertEqual(verify_comfyui_dependencies(**self.args)["status"], "incomplete")
        del self.info["PreviewTest"]
        self.info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = [[]]
        self.schema.write_text(json.dumps(self.info))
        check = verify_comfyui_dependencies(**self.args)
        self.assertEqual({e["code"] for e in check["differences"]}, {"missing_node", "unlisted"})
        self.assertEqual(lock_comfyui_dependencies(**self.args)["status"], "blocked")

    def test_external_schema_no_inventory_mix(self):
        del self.args["root"]
        report = lock_comfyui_dependencies(**self.args, hash_files=True)
        self.query.assert_not_called()
        self.assertEqual(report["snapshot_state"], "external_schema")
        self.assertTrue(report["unknown"])
