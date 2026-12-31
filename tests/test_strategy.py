import asyncio
import unittest

from nodepilot.tools.planner import plan_comfyui_workflow
from nodepilot.workflow.planner.plan import Intent


def plan(**kwargs):
    return asyncio.run(plan_comfyui_workflow(None, "art", **kwargs))


class Decisions(unittest.TestCase):
    def test_art(self):
        art = {"lighting": {"state": "locked", "value": "rim light"},
               "color": {"state": "preferred", "value": "teal"},
               "style": {"state": "open"}}
        r = plan(intent=Intent(subject="portrait"), strategy={"art_direction": art})
        self.assertEqual(r["intent"]["subject"], "portrait, teal")
        self.assertEqual(r["intent"]["lighting"], "rim light")
        art["color"]["state"] = "conflict"
        self.assertEqual(plan(strategy={"art_direction": art})["missing_fields"], ["color"])
        self.assertEqual(plan(strategy={"execute": True})["status"], "rejected")

    def test_capability_inventory(self):
        from nodepilot.workflow.capabilities.registry import catalog, check
        from nodepilot.workflow.workflow_editor.registry import NodeRegistry
        reg = NodeRegistry({}, "test")
        self.assertEqual(check(reg, "openpose", {})["status"], "missing_nodes")
        reg.nodes.update({n: {} for n in catalog()["openpose"]["nodes"]})
        self.assertEqual(check(reg, "openpose", {}, True)["status"], "unverified")
        reg.nodes["ControlNetLoader"] = {"input": {"required": {"control_net_name": [[]]}}}
        self.assertEqual(check(reg, "openpose", {}, True)["status"], "missing_asset")
        names = ["depthXL", "OpenPoseXL", "OpenPose_sd15"]
        reg.nodes["ControlNetLoader"] = {"input": {"required": {"control_net_name": [names]}}}
        self.assertEqual(check(reg, "openpose", {}, True)["candidates"], ["OpenPoseXL"])
        self.assertEqual(check(reg, "openpose", {"pose_model": names[-1]}, True)["status"],
                         "incompatible")

    def test_combinations(self):
        base = Intent(subject="portrait")
        strategy = {"selected": ["native_refinement", "style_lora", "openpose"]}
        r = plan(intent=base, strategy=strategy)
        self.assertTrue(r["intent"]["native_refine"])
        self.assertEqual(r["missing_assets"], ["checkpoint", "lora", "pose_image", "pose_model"])
        self.assertEqual(plan(intent=base, strategy=strategy, checkpoint="sd15")["status"], "blocked")
        self.assertEqual(plan(intent=Intent(subject="p", two_pass=False),
                              strategy=strategy)["status"], "blocked")
        self.assertEqual(plan(strategy={"selected": ["new_node"]})["status"], "needs_input")

    def test_preview_no_client(self):
        from unittest.mock import patch
        from nodepilot.workflow.workflow_editor.registry import NodeRegistry
        with patch.object(NodeRegistry, "load", return_value=NodeRegistry({}, "test")):
            r = plan(strategy={"preview_only": True, "selected": ["openpose"]})
        self.assertCountEqual(r["blocked"], ["openpose", "text_to_image"])
        self.assertEqual(len(r["capabilities"]), 5)

    def test_knowledge(self):
        from nodepilot.knowledge.registry import describe, lookup
        from nodepilot.workflow.parameters import load_presets, resolve_sampling
        config = load_presets()
        ckpt = "anime/Animagine-xl-4.0-opt.safetensors"
        card = describe(ckpt, config)
        self.assertEqual(card["configured_defaults"]["first"]["steps"], 36)
        self.assertIsNone(lookup("other.safetensors"))
        card["forbidden"]["scales"].clear()
        self.assertEqual(lookup(ckpt)["forbidden"]["scales"], [1.5, 2])
        sampling = resolve_sampling(config, checkpoint=ckpt, user_params={"cfg": 6})
        self.assertEqual(sampling["knowledge"]["evidence"]["confidence"], "limited")
        self.assertEqual(sampling["sampler"]["sources"]["cfg"], "user")

    def test_history(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from nodepilot.workflow.experience import service
        with tempfile.TemporaryDirectory() as tmp, patch.object(service, "ROOT", Path(tmp)):
            for i in range(5):
                data = dict(context={"models": ["base"]}, verdict="preferred", seed=i,
                            parameters={"7.steps": 36, "3.text": "private"})
                (Path(tmp) / f"{i}.json").write_text(json.dumps(data))
            self.assertFalse(service.strategy_history({"checkpoint": "base", "lora": "x"}))
            result = service.strategy_history({"checkpoint": "base"})
            self.assertEqual(len(result), 3)
            self.assertNotIn("private", str(result))
            self.assertEqual(result[0]["parameters"], {"7.steps": 36})

    def test_linework_advice_is_optional(self):
        from unittest.mock import patch
        from nodepilot.workflow.workflow_editor.registry import NodeRegistry
        schema = NodeRegistry({n: {} for n in ("KSampler", "VAEDecode", "SaveImage")}, "test")
        strategy = {"preview_only": True, "art_direction": {
            "details": {"state": "locked", "value": "clean lines"}}}
        with patch.object(NodeRegistry, "load", return_value=schema):
            result = plan(strategy=strategy)
            self.assertIn("native_refinement", result["recommended"])
            self.assertEqual(result["selected"], [])
            result = plan(strategy=strategy, intent=Intent(subject="p", two_pass=False))
            self.assertNotIn("native_refinement", result["recommended"])
            self.assertEqual(plan(strategy={"selected": ["style_lora"]})["status"], "needs_input")
