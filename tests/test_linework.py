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

    def test_each_pass_saves_its_own_image(self):
        for options in ({}, {"refine_scale": 1.5}):
            graph, nodes = self.build(**options)
            self.assertEqual(graph["base_output"]["filename_prefix"], "NodePilot/stage1")
            self.assertEqual(graph["output"]["filename_prefix"], "NodePilot/stage2")
            for save, sampler in (("base_output", "sampler"), ("output", "refine")):
                decode = nodes[graph[save]["images"][0]]
                self.assertEqual(decode["class_type"], "VAEDecode")
                self.assertEqual(nodes[decode["inputs"]["samples"][0]]["inputs"], graph[sampler])
        graph, nodes = self.build(two_pass=False)
        self.assertEqual(sum(n["class_type"] == "SaveImage" for n in nodes.values()), 1)
        self.assertEqual(graph["output"]["filename_prefix"], "NodePilot")

    def test_last_designed_stage_is_reviewed(self):
        from nodepilot.workflow.optimization.loop import review_outputs

        graph = {str(i): {"inputs": {"filename_prefix": f"NodePilot/stage{i}"}} for i in (1, 2, 3)}
        self.assertEqual(review_outputs(graph, {"3": "final", "1": "draft"}), {"3": "final"})
        self.assertEqual(review_outputs(graph, {"1": "draft"}), {})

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

    def test_blocked_recipes_never_reach_comfyui(self):
        from nodepilot.workflow.execution.client import _request

        for scale in (1.5, 2):
            _, nodes = self.build(refine_scale=scale, refine_user_params={"denoise": .32})
            with patch("urllib.request.build_opener") as opener:
                with self.assertRaisesRegex(WorkflowError, "nearest-exact"):
                    _request("/prompt", {"prompt": nodes})
                opener.assert_not_called()

    def test_style_and_conflicts(self):
        default, _ = self.build("portrait")
        self.assertNotIn("upscale", default)
        self.assertEqual((default["latent"]["width"], default["latent"]["height"]), (1152, 1728))
        self.assertEqual(default["refine"]["scheduler"], "sgm_uniform")
        self.assertNotIn("refine", self.build(two_pass=False)[0])
        for options in ({"width": 640}, {"native_refine": True, "refine_scale": 2},
                        {"native_refine": True, "two_pass": False}):
            with self.assertRaises(WorkflowError):
                self.build(**options)
