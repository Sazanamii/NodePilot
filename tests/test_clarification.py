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
            self.assertEqual(first["missing_fields"], ["theme", "composition", "variation"])
            self.assertFalse(first["steps"])
            self.assertNotIn("next_call", first)
            state = first["clarification"]
            state["answers"].update(style="清晰赛璐璐", theme="宁静", color="冷色", lighting="侧光")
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
        goal = "搭建人物工作流，严格复刻姿态，其他自由发挥"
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

    async def test_variation(self):
        goal = "搭建海边少女工作流"
        for mode in ("full", "compact"):
            first = await self.start(goal, mode=mode, build_only=True)
            choice = first["questions"][-1]
            self.assertEqual(choice["id"], "variation")
            self.assertEqual([o["label"] for o in choice["options"]], ["一致", "均衡", "多样", "探索"])
            instructions = set()
            for option in choice["options"]:
                state = first["clarification"]
                state["answers"].update(composition="全身", variation=option["label"] if mode == "full" else option["value"])
                ready = await self.start(goal, state, mode)
                self.assertEqual(ready["resolved_requirements"]["variation"], option["value"])
                instructions.add(ready["art_instruction"])
            self.assertEqual(len(instructions), 4)
        with self.assertRaises(ValueError):
            Clarification(answers={"variation": "unknown"})

    async def test_scene_direction(self):
        goal = "只搭建一个站在海边的动漫少女工作流"
        first = await self.start(goal)
        self.assertEqual(first["missing_fields"], ["theme", "composition", "variation"])
        self.assertIn("海边", first["questions"][1]["text"])
        self.assertEqual(first["questions"][0]["fields"], ["theme", "color", "lighting"])
        self.assertTrue(all("options" not in q for q in first["questions"][:-1]))
        art = first["art_direction"]
        self.assertEqual(len(art), 8)
        self.assertEqual(art["environment"], {"state": "locked", "value": "海边"})
        self.assertEqual(art["lighting"]["state"], "open")
        state = first["clarification"]
        state["answers"].update(theme="潮汐退去后的平静", color="青灰色混合铜绿",
                                composition="人物居右，左侧留白", lighting="低角度光")
        state["controls"] = {"color": "preferred"}
        done = await self.start(goal, state)
        self.assertTrue(done["can_proceed"])
        self.assertEqual(done["art_direction"]["color"]["state"], "preferred")
        self.assertEqual(done["art_direction"]["theme"]["value"], "潮汐退去后的平静")
        self.assertNotIn("submit_comfyui_workflow", done["steps"])

    async def test_control_and_conflict(self):
        goal = "搭建静物工作流，自由发挥"
        state = {"mode": "autonomous", "controls": {"lighting": "conflict", "style": "open"}}
        first = await self.start(goal, state)
        self.assertEqual(first["missing_fields"], ["lighting"])
        self.assertEqual(first["steps"], [])
        resumed = first["clarification"]
        resumed["answers"]["lighting"] = "天窗投影"
        ready = await self.start(goal, resumed)
        self.assertEqual(ready["art_direction"]["lighting"]["state"], "locked")
        self.assertEqual(ready["art_direction"]["style"]["state"], "open")
        self.assertTrue(ready["can_proceed"])

    async def test_open_preferred_and_strict(self):
        ready = await self.start("搭建静物工作流，尽量用暖色，不要逆光", {"creative_freedom": "strict"})
        self.assertTrue(ready["can_proceed"])
        self.assertEqual(ready["art_direction"]["color"]["state"], "preferred")
        self.assertEqual(ready["art_direction"]["lighting"]["value"], "不要逆光")
        still = await self.start("搭建一幅静物画工作流")
        self.assertFalse(any("人物" in q["text"] for q in still["questions"]))
        en = await self.start("Build an anime girl workflow at the beach")
        self.assertIn("feel", en["question"])

    async def test_framing_conflict_before_creative_questions(self):
        goal = "搭建人物工作流，必须全身同时必须脸部特写"
        result = await self.start(goal, {"mode": "autonomous"})
        self.assertEqual(result["reason_code"], "art_constraint")
        self.assertEqual(result["missing_fields"], ["composition"])
        state = result["clarification"]
        state["answers"]["composition"] = "全身"
        self.assertTrue((await self.start(goal, state))["can_proceed"])

    async def test_flower_field_original_brief(self):
        goal = "给我搭建背景春天，在花朵盛开的花田里面，拥抱自然的美少女，只搭建工作流，不用实际跑"
        result = await self.start(goal, {"mode": "autonomous"})
        self.assertEqual(result["clarification"]["mode"], "auto")
        self.assertEqual(result["missing_fields"], ["theme", "composition", "variation"])
        self.assertIn("花田", result["art_direction"]["environment"]["value"])
        self.assertIn("春天", result["art_direction"]["environment"]["value"])
        self.assertEqual(result["steps"], [])
        self.inventory.assert_not_called()
