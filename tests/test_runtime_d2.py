"""Local deterministic fixtures. No model, server, submit, training or network."""

import json
import unittest
from pathlib import Path

from nodepilot.runtime.cache import ScopedReadCache
from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.context import TaskContextFormatter
from nodepilot.runtime.contracts import Task
from nodepilot.workflow.workflow_editor.document import WorkflowDocument

ROOT = Path(__file__).resolve().parents[1]


def fixtures():
    doc = WorkflowDocument.load(ROOT / "examples/jk-v-sign-baseline.json")
    node = next(k for k, v in doc.data.items() if "cfg" in v["inputs"])
    yield "cfg", doc.summary(node)
    yield "pose", WorkflowDocument.load(ROOT / "examples/jk-v-sign-v2.json").summary()
    yield (
        "batch",
        dict(
            batch_id="b",
            status="done",
            images=[
                dict(filename=f"example_{i:04}.png", subfolder="output", type="output")
                for i in range(100)
            ],
        ),
    )
    yield (
        "diagnosis",
        dict(
            diagnostic_id="d",
            prompt_id="p",
            status="failed",
            errors=[dict(node_id="7", code="artifact", field="image", message="行位移异常" * 800)],
        ),
    )
    yield (
        "experiment",
        dict(
            batch_id="e", jobs=[dict(index=i, prompt_id=f"p{i}", state="pending") for i in range(6)]
        ),
    )


def measure():
    settings = YamlConfigLoader().load(str(ROOT / "runtime.yaml"))
    fmt = TaskContextFormatter(settings.context)
    cache = ScopedReadCache(settings.cache, "fixture", "local")
    task = Task(task_id="fixture", mode="standard")
    for name, data in fixtures():
        result = fmt.format_result(name, data)
        if name in ("pose", "cfg"):
            key = cache.key(task, "get_comfyui_workflow", {"fixture": name}, data["revision"])
            assert cache.get(key) is None
            cache.put(key, data, 60)
            assert cache.get(key) == data
        yield name, data, result


def size(data):
    return len(json.dumps(data, ensure_ascii=False))


class Baseline(unittest.TestCase):
    def test_outputs(self):
        rows = list(measure())
        self.assertEqual(len(rows), 5)
        for name, source, result in rows:
            with self.subTest(name=name):
                self.assertLessEqual(size(result), 3000)
                for key in ("revision", "batch_id", "prompt_id", "diagnostic_id"):
                    if key in source:
                        self.assertEqual(source[key], result[key])
                if name == "cfg":
                    self.assertEqual(
                        source["nodes"][0]["parameters"]["cfg"],
                        result["nodes"][0]["parameters"]["cfg"],
                    )
                if name == "diagnosis":
                    self.assertEqual(result["errors"][0]["node_id"], "7")
                if name == "experiment":
                    self.assertEqual(result, source)
                if name == "batch":
                    self.assertLess(size(result), size(source) // 5)


if __name__ == "__main__":
    for name, source, result in measure():
        print(name, size(source), size(result))
