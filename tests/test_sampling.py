import unittest
from pathlib import Path

from nodepilot.workflow.errors import WorkflowError
from nodepilot.workflow.parameters import load_presets, resolve_sampling


class SamplingTest(unittest.TestCase):
    def setUp(self):
        self.config = load_presets(str(Path(__file__).resolve().parents[1] / "presets.yaml"))

    def test_modes_and_priority(self):
        for guided, two_pass, expected in (
            (False, False, "standard"), (True, False, "guided"),
            (False, True, "first_pass"), (True, True, "guided"),
        ):
            result = resolve_sampling(self.config, guided=guided, two_pass=two_pass,
                                      agent_params={"steps": 30, "cfg": 4.5},
                                      user_params={"steps": 40})
            first = result["sampler"]
            self.assertEqual(first["preset"], expected)
            self.assertEqual(first["values"]["steps"], 40)
            self.assertEqual(first["sources"]["cfg"], "agent")
            self.assertEqual(first["sources"]["denoise"], "preset")
            self.assertEqual("refine" in result, two_pass)
            if two_pass:
                self.assertEqual(result["refine"]["values"]["denoise"], 0.65)
                self.assertEqual(result["refine"]["values"]["steps"], 25)

    def test_partial_preset_and_refine_override(self):
        self.config["sampling"]["presets"]["custom"] = {"steps": 16}
        result = resolve_sampling(self.config, two_pass=True, preset="custom",
                                  refine_user_params={"denoise": 0.35})
        self.assertEqual(result["sampler"]["sources"]["cfg"], "node_default")
        self.assertEqual(result["refine"]["values"]["denoise"], 0.35)

    def test_invalid_config_and_overrides(self):
        for options in ({"preset": "missing"}, {"refine_preset": "refine"},
                        {"user_params": {"steps": True}}, {"agent_params": {"seed": 42}},
                        {"agent_params": {"cfg": float("nan")}}, {"user_params": {"denoise": 2}}):
            with self.subTest(options=options), self.assertRaises(WorkflowError):
                resolve_sampling(self.config, **options)
        self.config["sampling"]["overridable"].remove("steps")
        with self.assertRaises(WorkflowError):
            resolve_sampling(self.config, agent_params={"steps": 30})
        with self.assertRaises(WorkflowError):
            load_presets("missing-config-for-sampling-test.yaml")

    def test_animagine_quality_profile(self):
        checkpoint = r"anime\Animagine-XL-4.0-Opt.safetensors"
        for guided in (True, False):
            result = resolve_sampling(self.config, checkpoint=checkpoint, guided=guided,
                                      two_pass=True, agent_params={"steps": 20, "scheduler": "beta"})
            self.assertEqual(result["sampler"]["values"], dict(
                sampler_name="dpmpp_3m_sde_gpu", scheduler="sgm_uniform", steps=36,
                cfg=5.5, denoise=1.0))
            self.assertEqual(result["refine"]["values"], dict(
                sampler_name="dpmpp_2m_sde_gpu", scheduler="karras", steps=26,
                cfg=4.5, denoise=0.32))
        result = resolve_sampling(self.config, checkpoint=checkpoint, user_params={"cfg": 6})
        self.assertEqual(result["sampler"]["values"]["cfg"], 6)
        self.assertEqual(result["sampler"]["sources"]["cfg"], "user")
        self.assertNotIn("refine", result)
        with self.assertRaises(WorkflowError):
            resolve_sampling(self.config, checkpoint=checkpoint, agent_params={"seed": 1})
        result = resolve_sampling(self.config, checkpoint=checkpoint, preset="standard")
        self.assertEqual(result["sampler"]["preset"], "standard")
