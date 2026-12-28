import json
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.server.fastmcp import FastMCP

from nodepilot.runtime.router import GoalRouter
from nodepilot.tools import register_tools
from nodepilot.tools.discovery import complete_inventory
from nodepilot.tools.features import Features, ImageQuality, Optimization

CASES = Path(__file__).with_name("fixtures") / "intent_cases.jsonl"


def full_tools():
    features = Features(
        image_quality=ImageQuality(enabled=True, python_check=True, vision_review=True),
        optimization=Optimization(enabled=True, auto_regenerate=True),
    )
    server = FastMCP("fixture")
    register_tools(server, features)
    return {tool.name for tool in server._tool_manager.list_tools()}


class IntentFixtureRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.full = full_tools()
        cls.router = GoalRouter()
        cls.rows = [
            json.loads(line)
            for line in CASES.read_text(encoding="utf8").splitlines()
            if line.strip()
        ]

    def route(self, row):
        enabled = self.full - set(row["disabled"])
        route = self.router.recommend(row["goal"], enabled, row["build_only_arg"])
        if route["route_status"] == "ready" and route["steps"][:1] == ["get_comfyui_inventory"]:
            route = complete_inventory(route, {"status": "mock"})
        return route

    def test_fixture_routing(self):
        matched, first_ok, ready = 0, 0, 0
        for row in self.rows:
            with self.subTest(case=row["id"], goal=row["goal"]):
                route = self.route(row)
                self.assertEqual(route["task"], row["task"])
                self.assertEqual(route["target"], row["target"])
                self.assertEqual(route["route_status"], row["route_status"])
                self.assertEqual(route["reason_code"], row["reason_code"])
                self.assertEqual(route["constraints"], row["constraints"])
                self.assertEqual(route["steps"], row["steps"])
                self.assertTrue(set(row["required"]) <= set(route["steps"]))
                self.assertFalse(set(row["forbidden"]) & set(route["steps"]))
                if route["route_status"] == "ready":
                    ready += 1
                    self.assertEqual(route["next_tool"], route["steps"][0])
                    if not row["first_step"] or route["next_tool"] in row["first_step"]:
                        first_ok += 1
                else:
                    self.assertIsNone(route["next_tool"])
                    self.assertEqual(route["steps"], [])
                if route["route_status"] == "needs_input":
                    self.assertTrue(route.get("question"))
                else:
                    self.assertNotIn("question", route)
                self.assertEqual(route["completed"], row["completed"])
                matched += 1
        self.assertGreaterEqual(matched / len(self.rows), 0.95)
        self.assertGreaterEqual(first_ok / ready, 0.95)

    def test_dependency_order(self):
        for row in self.rows:
            steps = row["steps"]
            if "get_comfyui_workflow" in steps and "apply_comfyui_workflow_patch" in steps:
                self.assertLess(
                    steps.index("get_comfyui_workflow"),
                    steps.index("apply_comfyui_workflow_patch"),
                    row["id"],
                )
            if "validate_comfyui_workflow" in steps and "submit_comfyui_workflow" in steps:
                self.assertLess(
                    steps.index("validate_comfyui_workflow"),
                    steps.index("submit_comfyui_workflow"),
                    row["id"],
                )
            if "get_comfyui_canvas" in steps and "patch_comfyui_canvas" in steps:
                self.assertLess(
                    steps.index("get_comfyui_canvas"),
                    steps.index("patch_comfyui_canvas"),
                    row["id"],
                )

    def test_quoted_words_and_filenames_do_not_retrigger(self):
        for goal, task in (
            ('把 a.json 的提示词改成 "train a lora, blur artifact"', "edit"),
            ("修改 train.json 的 CFG 到 5", "edit"),
            ("修改 compose.json 的步数", "edit"),
            ("诊断 blur.json 报错", "diagnose"),
        ):
            with self.subTest(goal=goal):
                route = self.router.recommend(goal, self.full)
                self.assertEqual(route["task"], task)
                self.assertNotIn("start_lora_training", route["steps"])
                self.assertNotIn("list_lora_templates", route["steps"])
                self.assertNotIn("probe_comfyui_workflow", route["steps"])
        pose = self.router.recommend("修改 compose.json 的步数", self.full)
        self.assertNotIn("generate_comfyui_pose", pose["steps"])

    def test_negation_scope(self):
        route = self.router.recommend("先修改 a.json 再跑，不要训练", self.full)
        self.assertEqual(
            route["steps"],
            [
                "get_comfyui_workflow",
                "apply_comfyui_workflow_patch",
                "validate_comfyui_workflow",
                "submit_comfyui_workflow",
                "wait_comfyui_job",
            ],
        )
        self.assertIn("no_training", route["constraints"])
        self.assertNotIn("start_lora_training", route["steps"])
        route = self.router.recommend("不要训练，只搭建动漫工作流", self.full)
        self.assertEqual(route["task"], "compose")
        self.assertIn("no_training", route["constraints"])
        self.assertNotIn("start_lora_training", route["steps"])


class EntryRouting(unittest.IsolatedAsyncioTestCase):
    async def test_entry_executes_inventory_and_reports_completion(self):
        features = Features(
            image_quality=ImageQuality(enabled=True, python_check=True, vision_review=True),
            optimization=Optimization(enabled=True, auto_regenerate=True),
        )
        server = FastMCP("entry")
        register_tools(server, features)
        calls = []

        def inventory(keyword=None):
            calls.append(keyword)
            return {"status": "mock", "keyword": keyword}

        with patch("nodepilot.tools.discovery.get_comfyui_inventory", side_effect=inventory):
            result = await server.call_tool("nodepilot_start", {"goal": "查模型", "keyword": "lora"})
            view = json.loads(result[0].text)
            self.assertEqual(view["route_status"], "complete")
            self.assertEqual(view["reason_code"], "query_complete")
            self.assertEqual(view["completed"], ["get_comfyui_inventory"])
            self.assertEqual(view["steps"], [])
            self.assertIsNone(view["next_tool"])
            self.assertEqual(view["inventory"], {"status": "mock", "keyword": "lora"})
            self.assertIn("schema_id", view)
            self.assertIn("tool_count", view)

            result = await server.call_tool(
                "nodepilot_start",
                {"goal": "只搭建动漫工作流，避免模糊，Batch Size 1，保存为 a.json"},
            )
            view = json.loads(result[0].text)
            self.assertEqual(view["completed"], ["get_comfyui_inventory"])
            self.assertEqual(view["steps"], ["compose_sdxl_workflow", "validate_comfyui_workflow"])
            self.assertEqual(view["next_tool"], "compose_sdxl_workflow")
            self.assertEqual(view["constraints"], ["no_submit", "no_training"])
            self.assertTrue(view["build_only"])

            before = len(calls)
            result = await server.call_tool("nodepilot_start", {"goal": "把这个改一下"})
            view = json.loads(result[0].text)
            self.assertEqual(view["route_status"], "needs_input")
            self.assertIsNone(view["next_tool"])
            self.assertEqual(view["steps"], [])
            self.assertTrue(view["question"])
            self.assertEqual(len(calls), before)
