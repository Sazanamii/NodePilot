import unittest

from nodepilot.runtime.config import SamplingSettings
from nodepilot.runtime.contracts import Task
from nodepilot.runtime.sampling import ReviewPlan


class Sampling(unittest.TestCase):
    def test_pilot_and_dedup(self):
        task = Task(task_id="t", mode="standard", requested_images=100)
        config = SamplingSettings(pilot_images=2, max_sample_images=8)
        plan = ReviewPlan(config, vision_enabled=True)
        self.assertEqual(plan.pilot_rounds(task, 2), 1)
        self.assertEqual(plan.pilot_rounds(task, 1), 2)
        candidates = [
            dict(path="pose", role="pose"),
            dict(path="a", sha256="x"),
            dict(path="b", sha256="x", valid=False),
            dict(path="c"),
            dict(path="c"),
        ]
        self.assertEqual(plan.select(task, candidates, 2), ["b", "c"])
        self.assertEqual(plan.select(task, candidates, 0), [])
        disabled = ReviewPlan(config, vision_enabled=False)
        self.assertEqual(disabled.pilot_rounds(task, 2), 0)
        self.assertEqual(disabled.select(task, candidates, 2), [])
