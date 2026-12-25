import json
import shutil
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from uuid import uuid4

from nodepilot.main import main


class InventoryTest(unittest.TestCase):
    def test_cli_views_and_cache_fallback(self):
        directory = Path("build", uuid4().hex).resolve()
        directory.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, directory)
        self.enterContext(chdir(directory))
        for name in ("first", "second"):
            root = Path(name)
            root.mkdir()
            (root / "main.py").touch()
            (root / "custom_nodes").mkdir()
            (root / "models/loras").mkdir(parents=True)
            (root / "models/loras/sample.safetensors").touch()

        def query(root, *options):
            with redirect_stdout(StringIO()) as output:
                code = main(["comfyui-info", "--cached", "--json", "--root", root, *options])
            self.assertEqual(code, 0)
            return json.loads(output.getvalue())

        summary = query("first")
        self.assertEqual(summary["summary"]["loras"], 1)
        compact = query("first", "--compact", "--keyword", "sample")
        self.assertNotIn("summary", compact)
        self.assertEqual(compact["snapshot_state"], "reused")
        self.assertEqual(compact["generated_at"], summary["generated_at"])
        full = query("second", "--full")
        self.assertEqual(full["snapshot_state"], "refreshed")
        self.assertNotIn("models", full)
        snapshot = Path(full["path"])
        report = json.loads(snapshot.read_text(encoding="utf8"))
        self.assertEqual(Path(report["comfyui_root"]), directory / "second")
        snapshot.write_text("invalid", encoding="utf8")
        self.assertEqual(query("second")["snapshot_state"], "refreshed")
