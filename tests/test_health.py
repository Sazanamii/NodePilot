import unittest
from pathlib import Path

from nodepilot.supervisor import review_workflow_result
from nodepilot.workflow.workflow_editor.document import WorkflowDocument
from nodepilot.workflow.workflow_editor.health import graph_health
from nodepilot.workflow.workflow_editor.registry import NodeRegistry


class HealthTest(unittest.TestCase):
    def test_warnings_and_reachability(self):
        doc = WorkflowDocument(Path("unused.json"), {})
        registry = NodeRegistry({}, "test")
        for key, kind, values in [
            ("1", "CheckpointLoaderSimple", dict(ckpt_name="same")),
            ("2", "CheckpointLoaderSimple", dict(ckpt_name="same")),
            ("3", "EmptyLatentImage", {}),
            ("4", "KSampler", dict(model=["1", 0], latent_image=["3", 0], denoise=0.5)),
            ("5", "CustomOutput", dict(source=["4", 0])),
        ]:
            doc.canvas["nodes"].append(dict(id=int(key)))
            doc.data[key] = dict(class_type=kind, inputs=values)
            registry.nodes[kind] = dict(output_node=key == "5")
        health = graph_health(doc, registry)
        self.assertFalse(health["blockers"])
        self.assertEqual({(w["node_id"], w["code"]) for w in health["warnings"]},
                         {("2", "duplicate_loader"), ("2", "unused_branch"), ("4", "partial_empty_latent")})
        registry.nodes["CustomOutput"].clear()
        health = graph_health(doc, registry)
        self.assertFalse(health["blockers"])
        self.assertNotIn("unused_branch", [w["code"] for w in health["warnings"]])
        doc.canvas["nodes"][0]["mode"] = 4
        result = review_workflow_result("execution", dict(valid=True, **graph_health(doc, registry)))
        self.assertEqual(result["findings"][0]["category"], "workflow_editor")
