import shutil
import unittest
from pathlib import Path
from uuid import uuid4

from PIL import Image

from nodepilot.supervisor import review_workflow_result
from nodepilot.workflow.image_quality import inspect_comfyui_images


class QualityTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("build", uuid4().hex).resolve()
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.path = self.root / "test.png"
        Image.new("RGB", (64, 48), "white").save(self.path)

    def test_batch_and_supervisor(self):
        bad = self.root / "bad.png"
        bad.write_bytes(b"broken")
        result = inspect_comfyui_images([str(bad), str(self.path)], min_width=128)
        self.assertEqual([e["code"] for e in result["errors"]],
                         ["unreadable_image", "low_resolution", "solid_color"])
        self.assertEqual(result["images"][1]["metrics"]["bright_fraction"], 1)
        review = review_workflow_result("image_quality", result)
        self.assertEqual(review["status"], "needs_review")
        self.assertEqual(review["findings"][0]["category"], "image_quality")

    def test_midtones(self):
        image = Image.new("RGB", (64, 48), "#444444")
        image.paste("#bbbbbb", (0, 0, 32, 48))
        image.save(self.path)
        self.assertTrue(inspect_comfyui_images([str(self.path)])["valid"])

    def test_control_images_and_shift(self):
        self.assertTrue(inspect_comfyui_images(["examples/jk-v-pose.png"])["valid"])
        self.assertTrue(inspect_comfyui_images([str(self.path)], role="mask")["valid"])
        image = Image.new("L", (64, 48), 64)
        image.paste(192, (16, 0, 32, 24))
        image.paste(192, (20, 24, 36, 48))
        image.save(self.path)
        metrics = inspect_comfyui_images([str(self.path)])["images"][0]["metrics"]
        self.assertGreater(metrics["laplacian_variance"], 0)
        self.assertGreater(metrics["high_pass_energy"], 0)
        self.assertGreater(metrics["gradient_ratio_xy"], 1)
        shift = metrics["row_shift"]["strongest"][0]
        self.assertEqual((shift["row"], shift["dx"]), (24, 4))
