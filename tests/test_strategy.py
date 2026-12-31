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
        self.assertEqual(check(reg, "openpose", {}, True)["status"], "missing_asset")
        names = ["depthXL", "OpenPoseXL", "OpenPose_sd15"]
        reg.nodes["ControlNetLoader"] = {"input": {"required": {"control_net_name": [names]}}}
        self.assertEqual(check(reg, "openpose", {}, True)["candidates"], ["OpenPoseXL"])
        self.assertEqual(check(reg, "openpose", {"pose_model": names[-1]}, True)["status"],
                         "incompatible")
