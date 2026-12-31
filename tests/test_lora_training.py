import shutil
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from nodepilot.workflow.lora_training import jobs as training
from nodepilot.workflow.lora_training import templates


class TrainingTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path("build", uuid4().hex).resolve()
        self.folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.folder)
        self.enterContext(patch.object(training, "JOBS", self.folder))

    def test_background_status(self):
        for exit_code, expected in [(0, "success"), (1, "error")]:
            output = self.folder / f"test{exit_code}.safetensors"
            plan = dict(cwd=str(self.folder), output=str(output), command=[
                sys.executable, "-c",
                "import pathlib,sys; print('mock run'); pathlib.Path(sys.argv[1]).touch(); sys.exit(int(sys.argv[2]))",
                str(output), str(exit_code)])
            # The worker releases active.lock before Windows closes inherited log handles.
            spawn = training.subprocess.Popen

            def start_worker(*args, **kwargs):
                process = spawn(*args, **kwargs)
                self.addCleanup(process.wait, timeout=10)
                return process

            with patch.object(training, "plan_lora_training", return_value=plan), patch.object(
                    training.subprocess, "Popen", side_effect=start_worker):
                result = training.start_lora_training("fake", "test")
            for _ in range(100):
                status = training.get_lora_job(result["job_id"])
                if status["state"] != "running" and not (self.folder / "active.lock").exists():
                    break
                time.sleep(0.05)
            self.assertEqual(status["state"], expected, status)
            self.assertIn("mock run", status["log_tail"])

    def test_training_steps(self):
        with patch.object(templates, "_recipe", return_value={"max_train_steps": "50"}):
            self.assertEqual(templates.training_steps("train_test_50"), 50)
        for value in (None, "", "0", "-1", "steps"):
            with patch.object(templates, "_recipe", return_value={"max_train_steps": value}):
                with self.assertRaises(ValueError):
                    templates.training_steps("train_test_50")

    def test_conflicts(self):
        with self.assertRaises(ValueError):
            training.start_lora_training("train_full_1500", "../escape")
        self.assertFalse((self.folder / "active.lock").exists())
        (self.folder / "active.lock").touch()
        with self.assertRaises(ValueError):
            training.start_lora_training("fake", "test")
        self.assertTrue((self.folder / "active.lock").exists())
