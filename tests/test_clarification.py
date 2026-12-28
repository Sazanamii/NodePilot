import json
import os
import unittest
from unittest.mock import patch

from nodepilot.mcp_server import create_server
from nodepilot.runtime.clarification.resolver import Clarification


class ClarificationTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        inventory = patch("nodepilot.tools.discovery.get_comfyui_inventory", return_value={})
        self.inventory = inventory.start()
        self.addCleanup(inventory.stop)

    async def start(self, goal, state=None, mode="full", **kwargs):
        with patch.dict(os.environ, NODEPILOT_TOOL_MODE=mode):
            server = create_server()
        result = await server.call_tool("nodepilot_start", dict(
            goal=goal, clarification=state, **kwargs))
        return result[1] if isinstance(result, tuple) else json.loads(result[0].text)

    async def test_resume(self):
        for mode in ("full", "compact"):
            goal = "帮我搭建一个动漫人物工作流，画质高一点"
            first = await self.start(goal, mode=mode, build_only=True)
            self.assertEqual(first["missing_fields"], ["style", "composition"])
            self.assertFalse(first["steps"])
            self.assertNotIn("next_call", first)
            state = first["clarification"]
            state["answers"]["style"] = "清晰赛璐璐"
            second = await self.start(goal, state, mode)
            self.assertEqual(second["missing_fields"], ["composition"])
            state = second["clarification"]
            state["answers"].update(composition="全身", style="水彩")
            state["additional_requirements"] = "右手比耶，并出图"
            done = await self.start(goal, state, mode)
            self.assertTrue(done["can_proceed"])
            self.assertEqual(done["resolved_requirements"]["style"], "水彩")
            self.assertIn("generate_comfyui_pose", done["steps"])
            self.assertNotIn("submit_comfyui_workflow", done["steps"])
            self.assertEqual("next_call" in done, mode == "compact")
        self.assertEqual(self.inventory.call_count, 2)

    async def test_reference_and_limit(self):
        goal = "搭建人物工作流，严格复刻姿态"
        state = {"mode": "autonomous"}
        for i in range(3):
            r = await self.start(goal, state)
            self.assertFalse(r["can_proceed"])
            self.assertEqual(len(r["questions"]), int(i < 2))
            state = r["clarification"]
        self.inventory.assert_not_called()
        state["answers"]["reference"] = "pose.png"
        done = await self.start(goal, state)
        self.assertTrue(done["can_proceed"])
        self.assertNotIn("generate_comfyui_pose", done["steps"])

    async def test_modes(self):
        self.assertTrue((await self.start("搭建人物工作流，自由发挥"))["can_proceed"])
        self.assertTrue((await self.start("搭建水彩全身人物工作流"))["can_proceed"])
        r = await self.start("搭建人物工作流", {"mode": "interactive"})
        self.assertEqual(len(r["questions"]), 3)
        state = r["clarification"]
        with self.assertRaises(ValueError):
            Clarification(**state).bind("another task", False)
        self.inventory.reset_mock()
        state["cancelled"] = True
        result = await self.start("搭建人物工作流", state)
        self.assertEqual(result["route_status"], "cancelled")
        self.inventory.assert_not_called()
