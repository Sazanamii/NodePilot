import shutil
import unittest
from pathlib import Path
from uuid import uuid4

from PIL import Image

from nodepilot.workflow.errors import WorkflowError
from nodepilot.workflow.optimization.history import RunHistory, get_optimization_history
from nodepilot.workflow.workflow_editor.document import WorkflowDocument


class OptimizationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("build", uuid4().hex).resolve()
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.run = str(self.root / "run")
        self.image = self.root / "result.png"
        Image.new("RGB", (32, 32), "red").save(self.image)

    def test_history_preserves_best_and_limit(self):
        doc = WorkflowDocument(self.root / "original.json", {})
        history = RunHistory(self.run, 2, "portrait")
        history.begin(doc)
        history.capture([self.image])
        history.compare("current")
        Image.new("RGB", (32, 32), "blue").save(self.image)
        doc.canvas["revision"] += 1
        history.begin(doc)
        history.capture([self.image])
        history.compare("tie")
        result = get_optimization_history(self.run)
        self.assertEqual(result["best"]["index"], 1)
        self.assertNotEqual(result["best"]["revision"], doc.revision)
        with Image.open(result["best"]["image_path"]) as best:
            self.assertEqual(best.getpixel((0, 0)), (255, 0, 0))
        with self.assertRaises(WorkflowError):
            history.begin(doc)
        with self.assertRaises(WorkflowError):
            RunHistory(self.run, 2, "again")
        with self.assertRaises(WorkflowError):
            RunHistory(str(self.root / "excess"), 6, "too many")
