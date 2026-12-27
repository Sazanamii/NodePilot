import unittest
from unittest.mock import patch

from nodepilot.workflow.composition import compose_sdxl_workflow
from nodepilot.workflow.errors import WorkflowError
from nodepilot.workflow.parameters.linework import CHECKPOINT, review_linework


class LineworkTests(unittest.TestCase):
    def build(self, subject="clean anime lineart", **options):
        with patch("nodepilot.workflow.composition.builder.apply_workflow_patch", return_value={}) as save:
            result = compose_sdxl_workflow("test.json", CHECKPOINT, subject, **options)
        nodes = {op["node_id"]: op for op in save.call_args.args[1] if op["op"] == "add_node"}
        return {role: nodes[key]["inputs"] for role, key in result["roles"].items()}, nodes

    def test_native_wiring(self):
        graph, nodes = self.build(width=1152, height=1728)
        self.assertNotIn("upscale", graph)
        self.assertEqual(graph["latent"]["height"], 1728)
        source = graph["refine"]["latent_image"][0]
        self.assertEqual(nodes[source]["inputs"], graph["sampler"])
        self.assertEqual(graph["refine"]["denoise"], 0.32)
        self.assertFalse(review_linework(nodes))

    def test_scale_and_manual_override(self):
        graph, nodes = self.build(refine_scale=1.5)
        self.assertEqual(graph["refine"]["denoise"], 0.50)
        self.assertFalse(review_linework(nodes))
        graph, nodes = self.build(refine_scale=2, refine_user_params={"denoise": 0.28})
        self.assertEqual(graph["refine"]["denoise"], 0.28)
        self.assertEqual(review_linework(nodes)[0]["reason"], "latent_upscale_low_denoise")

    def test_style_and_conflicts(self):
        self.assertIn("upscale", self.build("watercolor, clean lineart")[0])
        self.assertNotIn("refine", self.build(two_pass=False)[0])
        for options in ({"width": 640}, {"native_refine": True, "refine_scale": 2},
                        {"native_refine": True, "two_pass": False}):
            with self.assertRaises(WorkflowError):
                self.build(**options)
