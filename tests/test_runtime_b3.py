import json
import unittest
from pathlib import Path

from nodepilot.runtime.contracts import Task
from nodepilot.runtime.router import GoalRouter


class Routing(unittest.TestCase):
    def test_subset(self):
        task = Task(task_id="one", mode="standard")
        enabled = ("get_comfyui_inventory", "generate_comfyui_pose", "start_lora_training")
        route = GoalRouter().candidates
        self.assertEqual(route(task, "姿态", enabled), enabled[:2])
        self.assertEqual(route(task, "训练", enabled[:2]), enabled[:1])
        self.assertFalse(route(task, "实验", ()))

    def test_creation_brief_does_not_request_gpu(self):
        enabled = {"get_comfyui_inventory", "compose_sdxl_workflow", "validate_comfyui_workflow",
                   "submit_comfyui_workflow", "wait_comfyui_job", "get_comfyui_workflow",
                   "batch_generate_comfyui", "inspect_comfyui_images"}
        route = GoalRouter().recommend
        brief = "搭建动漫工作流，避免模糊，Batch Size 1，校验后保存成 test.json，不需要进行跑图测试"
        result = route(brief, enabled)
        self.assertEqual(result["task"], "compose")
        self.assertTrue(result["build_only"])
        self.assertEqual(result["steps"], ["get_comfyui_inventory", "compose_sdxl_workflow",
                                           "validate_comfyui_workflow"])
        for text in ("Build a workflow without rendering", "搭建并出图"):
            self.assertNotIn("submit_comfyui_workflow", route(text, enabled, True)["steps"])
        self.assertEqual(route("搭建并出图", enabled)["steps"][-2:],
                         ["submit_comfyui_workflow", "wait_comfyui_job"])

    def test_recommendations_respect_features(self):
        route = GoalRouter().recommend
        self.assertEqual(route("批量出图", set())["steps"], [])
        self.assertEqual(route("修改工作流", {"get_comfyui_inventory"})["steps"], [])
        self.assertEqual(route("诊断模糊", {"inspect_comfyui_images"})["steps"],
                         ["inspect_comfyui_images"])
        self.assertEqual(route("仅搭建分支工作流", {"apply_comfyui_workflow_patch"})["steps"],
                         ["apply_comfyui_workflow_patch"])


class FixtureCorpus(unittest.TestCase):
    path = Path(__file__).with_name("fixtures") / "intent_cases.jsonl"

    def test_corpus_shape_and_coverage(self):
        rows = [json.loads(line) for line in self.path.read_text(encoding="utf8").splitlines() if line.strip()]
        self.assertGreaterEqual(len(rows), 120)
        self.assertEqual(len({row["id"] for row in rows}), len(rows))
        self.assertGreaterEqual(len({row["goal"] for row in rows}), 120)
        keys = {"id", "goal", "build_only_arg", "disabled", "task", "target", "route_status",
                "reason_code", "constraints", "steps", "required", "forbidden", "first_step",
                "completed"}
        targets = {"new", "file", "canvas", "image", "job", "training", "inventory", "unknown"}
        statuses = {"ready", "needs_input", "unsupported", "complete"}
        constraints = {"preview_only", "no_submit", "no_training", "no_overwrite"}
        for row in rows:
            self.assertTrue(keys <= row.keys(), row["id"])
            self.assertIn(row["target"], targets, row["id"])
            self.assertIn(row["route_status"], statuses, row["id"])
            self.assertTrue(set(row["constraints"]) <= constraints, row["id"])
            self.assertFalse(set(row["required"]) & set(row["forbidden"]), row["id"])
            self.assertIsInstance(row["first_step"], list, row["id"])
            self.assertIsInstance(row["disabled"], list, row["id"])
        self.assertTrue(any(row["disabled"] for row in rows))
        self.assertTrue(any(row["build_only_arg"] for row in rows))
        self.assertEqual(
            {"matched", "query_complete", "edit_existing", "experiment_preview",
             "ambiguous_target", "file_batch_unavailable", "required_tool_disabled",
             "unrecognized_goal"},
            {row["reason_code"] for row in rows},
        )
        self.assertEqual(statuses, {row["route_status"] for row in rows})
        self.assertEqual(constraints, {item for row in rows for item in row["constraints"]})
