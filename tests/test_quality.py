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
