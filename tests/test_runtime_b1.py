import json
import unittest
from pathlib import Path

from nodepilot.runtime.config import ContextSettings
from nodepilot.runtime.context import TaskContextFormatter
from nodepilot.workflow.workflow_editor.document import WorkflowDocument


def formatter(budget=3000):
    return TaskContextFormatter(ContextSettings(
        default_detail="summary", max_return_chars=budget, max_node_candidates=5))


class ContextTests(unittest.TestCase):
    def test_batch_pagination(self):
        fmt = formatter()
        images = [{"file": f"{i}.png"} for i in range(100)]
        result = dict(images=images, revision="v2", prompt_id="p", batch_id="b",
                      resume_params={"batch_id": "b"}, status="failed",
                      errors=[dict(node_id=4, field="cfg", code="invalid")])
        out = fmt.format_result("batch", result)
        self.assertEqual(out["images"]["total"], 100)
        self.assertEqual(len(out["images"]["items"]), 5)
        for key in result.keys() - {"images"}:
            self.assertEqual(out[key], result[key])
        offset, actual = 0, []
        while offset is not None:
            page = fmt.page(out["detail_ref"], ("images",), offset)
            actual.extend(page["items"])
            offset = page["next_offset"]
        self.assertEqual(images, actual)
        actual[0]["file"] = "changed"
        self.assertEqual(fmt.page(out["detail_ref"], ("images",))["items"][0], images[0])

    def test_unicode_budget(self):
        fmt = formatter(300)
        message = '错误"\n' * 2000
        result = dict(errors=[dict(message=message, node_id="7", field="cfg", code="bad")],
                      prompt_id="123", revision="r", resume={"step": 2})
        out = fmt.format_result("validate", result)
        self.assertLessEqual(len(json.dumps(out, ensure_ascii=False)), 300)
        self.assertEqual(out["errors"][0]["node_id"], "7")
        self.assertEqual(out["resume"], {"step": 2})
        ref = out["detail_ref"]
        self.assertEqual(fmt.page(ref, ("errors",))["expand"], 0)
        offset, parts = 0, []
        while offset is not None:
            page = fmt.page(ref, ("errors", 0, "message"), offset)
            self.assertLessEqual(len(json.dumps(page, ensure_ascii=False)), 300)
            parts.append(page["items"])
            offset = page["next_offset"]
        self.assertEqual("".join(parts), message)

    def test_scoped_and_filtered(self):
        fmt = formatter()
        source = {"nested": {"apiKey": "hidden", "write_token": "hidden",
                             "msg": "Bearer hidden", "image": "data:image/png;base64,hidden"},
                  "nodes": list(range(20))}
        out = fmt.format_result("search", source)
        ref = out["detail_ref"]
        self.assertNotIn("hidden", str(out))
        self.assertNotIn("hidden", str(fmt.page(ref)))
        self.assertIn("hidden", str(source))
        with self.assertRaises(KeyError):
            formatter().page(ref)
        with self.assertRaises(KeyError):
            fmt.page("../runtime.yaml")
        with self.assertRaises(ValueError):
            fmt.page(ref, ("nodes", -1))

    def test_detail(self):
        fmt = formatter()
        source = {"nodes": list(range(8)), "text": "x" * 300}
        self.assertEqual(fmt.format_result("read", source, "full"), source)
        self.assertEqual(fmt.format_result("read", source, "normal")["text"], source["text"])
        self.assertEqual(fmt.format_result("read", source)["text"]["length"], 300)
        self.assertIn("detail_ref", formatter(200).format_result("read", source, "full"))

    def test_graph_levels(self):
        fmt = formatter()
        doc = WorkflowDocument.load(Path(__file__).resolve().parents[1] /
                                    "examples/jk-v-sign-baseline.json")
        graph = doc.canvas
        zero = fmt.workflow_view(graph, 0)
        self.assertEqual(zero["revision"], doc.revision)
        self.assertNotIn("nodes", zero)
        one = fmt.workflow_view(graph, 1)
        self.assertEqual(one["nodes"], doc.summary()["nodes"])
        link = graph["links"][0]
        two = fmt.workflow_view(graph, 2, str(link[1]))
        self.assertIn(str(link[3]), [n["node_id"] for n in two["node"]["downstream"]])
        self.assertIn("parameters", two["node"])
        with self.assertRaises(ValueError):
            fmt.workflow_view(graph, 2)
        three = fmt.workflow_view(graph, 3)
        self.assertIn("detail_ref", three)
        self.assertNotIn("canvas", three)
        self.assertEqual(fmt.page(three["detail_ref"], ("canvas", "nodes"))["total"],
                         len(graph["nodes"]))
        self.assertEqual(formatter(200000).workflow_view(graph, 3)["canvas"], graph)
        self.assertEqual(doc.revision, zero["revision"])
