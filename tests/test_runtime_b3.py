import unittest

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
