import unittest

from nodepilot.runtime.cache import ScopedReadCache
from nodepilot.runtime.config import CacheSettings
from nodepilot.runtime.contracts import Task


class CacheTests(unittest.TestCase):
    def test_scope(self):
        now = [0]
        settings = CacheSettings(inventory=True, node_schema=True, workflow_summary=True)
        cache = ScopedReadCache(settings, "a", "s", clock=lambda: now[0])
        task = Task(task_id="t", mode="standard")

        def key(tool="get_comfyui_workflow", version="1", instance=cache, **args):
            return instance.key(task, tool, args, version)

        k = key(a=1, b=2)
        self.assertEqual(k, key(b=2, a=1))
        self.assertNotEqual(k, key(version="2", a=1, b=2))
        self.assertNotEqual(k, key(instance=ScopedReadCache(settings, "b", "s"), a=1, b=2))
        for name in ("get_comfyui_job", "patch_comfyui_canvas", "submit_comfyui_workflow"):
            self.assertFalse(key(name))
        cache.put(k, {"nodes": [1]}, 3)
        cache.get(k)["nodes"].clear()
        self.assertEqual(cache.get(k)["nodes"], [1])
        now[0] = 3
        self.assertIsNone(cache.get(k))
        cache.put(k, {"nested": [{"writeToken": "private"}]}, 10)
        self.assertIsNone(cache.get(k))
        cache.put(k, {}, 10)
        self.assertFalse(key(a=1, b=2, refresh=True))
        self.assertIsNone(cache.get(k))

    def test_version_fast_path(self):
        from unittest.mock import patch
        from pathlib import Path
        import hashlib
        import tempfile

        cache = ScopedReadCache(
            CacheSettings(inventory=True, node_schema=True, workflow_summary=True), "w", "s"
        )
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("hashlib.file_digest", wraps=hashlib.file_digest) as hashed,
        ):
            path = Path(folder) / "doc"
            path.write_bytes(b"one")
            v = cache.file_version(path)
            self.assertEqual(cache.file_version(path), v)
            self.assertEqual(hashed.call_count, 1)
            self.assertEqual(cache.file_version(path, refresh=True), v)
            path.write_bytes(b"changed")
            self.assertNotEqual(cache.file_version(path), v)
            self.assertEqual(hashed.call_count, 3)
