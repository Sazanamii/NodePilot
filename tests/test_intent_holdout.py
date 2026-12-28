"""Independent regressions from real review prompts."""
import unittest
from nodepilot.runtime.intent import analyze
from nodepilot.runtime.router import GoalRouter

ENABLED = {"get_comfyui_workflow", "apply_comfyui_workflow_patch",
           "validate_comfyui_workflow", "submit_comfyui_workflow",
           "compose_sdxl_workflow", "wait_comfyui_job", "plan_lora_training",
           "start_lora_training"}


class IntentHoldout(unittest.TestCase):
    def test_safe_actions(self):
        for goal, expected in (
            ("检查 a.json 能不能运行", "validate"),
            ("校验 a.json，先不要运行", "validate"),
            ("修改 a.json 的输出图片保存路径", "edit"),
            ("validate a.json, do not execute", "validate"),
            ("修改 a.json，别直接出图", "edit"),
            ("搭建一个可以运行的工作流", "compose"),
            ("校验 海岸水彩.json", "validate"),
            ("校验gpt-6.3-海岸水彩.json", "validate"),
            ('把 "a.json" 的步数改成30，另存为 "b.json"', "edit"),
            ("先给训练计划，不要直接开始训练", "training"),
        ):
            with self.subTest(goal=goal):
                r = GoalRouter().recommend(goal, ENABLED)
                self.assertEqual((r["task"], r["route_status"]), (expected, "ready"))
                self.assertFalse({"submit_comfyui_workflow", "start_lora_training"} & set(r["steps"]))

    def test_paths_and_execution(self):
        file = r"D:\我的画布\人物 v1.3.json"
        a = analyze(f"修改“{file}”，另存为“水彩 2.json”")
        self.assertEqual(a.source_files, (file,))
        self.assertEqual(a.output_files, ("水彩 2.json",))
        self.assertEqual(analyze("校验 海岸水彩.json").files, ("海岸水彩.json",))
        self.assertTrue(analyze("请运行 海岸水彩.json").run)
        self.assertFalse(analyze("请运行 海岸水彩.json", True).run)
        self.assertTrue(analyze("运行 a.json 吗？").uncertain)
