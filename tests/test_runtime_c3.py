import unittest
from pathlib import Path

from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.contracts import Action, Task
from nodepilot.runtime.policy import RuntimePolicy


class PolicyTests(unittest.TestCase):
    def test_permissions(self):
        config = YamlConfigLoader().load(str(Path(__file__).resolve().parents[1] / "runtime.yaml"))
        policy = RuntimePolicy(config, ("submit_comfyui_workflow", "start_lora_training"))
        self.assertEqual(policy.choose_mode("修改CFG"), "quick")
        self.assertEqual(policy.choose_mode("生成一张图"), "standard")
        self.assertEqual(policy.choose_mode("对照实验"), "experiment")
        self.assertEqual(policy.choose_mode("优化", "quick"), "quick")
        task = Task(task_id="t", mode="fine", build_only=True)
        for tool in ("submit_comfyui_workflow", "start_lora_training", "disabled"):
            a = Action(action_id="x", tool=tool, origin="automatic")
            self.assertEqual(policy.evaluate(task, a).status, "deny")
