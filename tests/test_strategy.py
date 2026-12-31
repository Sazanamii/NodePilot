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
