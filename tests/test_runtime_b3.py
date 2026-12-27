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

