import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from nodepilot.runtime.config import YamlConfigLoader

CONFIG = Path(__file__).resolve().parents[1] / "runtime.yaml"


class Configuration(unittest.TestCase):
    def test_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "custom.yaml"
            path.write_text(
                CONFIG.read_text(encoding="utf8").replace('"off"', "observe"), encoding="utf8"
            )
            with patch.dict(os.environ, NODEPILOT_RUNTIME_PATH=str(path)):
                self.assertEqual(YamlConfigLoader().load().rollout, "observe")
                self.assertEqual(YamlConfigLoader().load(str(CONFIG)).rollout, "off")

    def test_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.yaml"
            for replacement in (
                "version: 1\n  version: 1",
                "unknown: 1",
                "version: -1",
                "version: 1\n  unknown: 1",
            ):
                path.write_text(
                    CONFIG.read_text(encoding="utf8").replace("version: 1", replacement),
                    encoding="utf8",
                )
                with self.assertRaises(ValueError):
                    YamlConfigLoader().load(str(path))

    def test_old_v1_no_mutation(self):
        import yaml
        from nodepilot.runtime.config import RuntimeFile

        raw = yaml.safe_load(CONFIG.read_text(encoding="utf8"))
        for row in raw["runtime"]["modes"].values():
            for key in ("max_training_steps", "max_gpu_seconds", "max_probe_nodes"):
                del row[key]
        cfg = RuntimeFile.model_validate(raw).runtime
        self.assertEqual(cfg.modes["standard"].max_training_steps, 0)
        self.assertNotIn("max_training_steps", raw["runtime"]["modes"]["quick"])
        raw["runtime"]["modes"]["quick"]["max_gpu_seconds"] = 1
        with self.assertRaises(ValueError):
            RuntimeFile.model_validate(raw)
