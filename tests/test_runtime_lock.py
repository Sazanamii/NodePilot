import copy
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from nodepilot.workflow.workflow_editor import patch as editor
from nodepilot.workflow.errors import WorkflowError


class Editing(unittest.TestCase):
    def test_concurrent_in_place(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.json"
            graph = Path(__file__).resolve().parents[1] / "examples/jk-v-sign-baseline.json"
            path.write_bytes(graph.read_bytes())
            revision = editor.WorkflowDocument.load(path).revision
            both_loaded = threading.Barrier(2)

            def prepare(doc, ops, *_):
                both_loaded.wait(5)
                doc = copy.deepcopy(doc)
                doc.canvas["nodes"][ops[0]]["title"] = "updated"
                return doc, [], []

            def edit(index):
                try:
                    return editor.apply_workflow_patch(
                        path, [index], path, revision, overwrite=True
                    )["success"]
                except WorkflowError as exc:
                    self.assertIn("changed during edit", str(exc))
                    return False

            with (
                patch.object(editor.NodeRegistry, "load"),
                patch.object(editor, "prepare_patch", prepare),
                ThreadPoolExecutor(2) as pool,
            ):
                self.assertEqual(sorted(pool.map(edit, (0, 1))), [False, True])

    def test_second_process_same_file(self):
        import multiprocessing
        from nodepilot.workflow.workflow_editor.locking import workflow_lock

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "concurrent.json"
            with workflow_lock(path):
                job = multiprocessing.Process(target=check_locked, args=(path,))
                job.start()
                job.join(10)
                self.assertEqual(job.exitcode, 0)
            with workflow_lock(path, timeout=0.1):
                pass


def check_locked(path):
    from nodepilot.workflow.workflow_editor.locking import workflow_lock

    with workflow_lock(path.with_name("other.json"), timeout=0.1):
        pass
    try:
        with workflow_lock(path, timeout=0.1):
            raise AssertionError("conflicting process acquired the same lock")
    except WorkflowError:
        pass
