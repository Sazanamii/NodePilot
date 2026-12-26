import json
import shutil
import unittest
from pathlib import Path
from uuid import uuid4

from nodepilot.supervisor import review_workflow_result
from nodepilot.workflow.connections import auto_connect_workflow
from nodepilot.workflow.workflow_editor import WorkflowError, apply_workflow_patch


def schema(outputs, **inputs):
    return {"output": outputs, "input": {"required": {k: [v] for k, v in inputs.items()}}}


class ConnectionTest(unittest.TestCase):
    def setUp(self):
        root = Path("build", uuid4().hex).resolve()
        root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, root)
        self.path = root / "draft.json"
        self.info = root / "schema.json"
        self.info.write_text(json.dumps({
            "Loader": schema(["CLIP", "MODEL"]),
            "Prompt": schema(["CONDITIONING"], clip="CLIP"),
            "Sampler": schema(["LATENT"], model="MODEL", positive="CONDITIONING",
                              negative="CONDITIONING", steps="INT"),
            "Pass": schema(["IMAGE"], image="IMAGE"),
            "Any": schema(["*"]),
            "Pair": schema(["IMAGE"], left="IMAGE", right="IMAGE"),
            "Image": schema(["IMAGE"]),
            "Union": schema([], source="IMAGE,MASK"),
        }))

    def create(self, *kinds):
        ops = [dict(op="add_node", node_id=str(i), class_type=kind)
               for i, kind in enumerate(kinds, 1)]
        result = apply_workflow_patch(self.path, ops, create=True, draft=True,
                                      object_info_path=self.info)
        self.assertTrue(result["success"], result)

    def check(self, **kwargs):
        return auto_connect_workflow(str(self.path), object_info_path=str(self.info), **kwargs)

    def test_isolated_removal_requires_opt_in_and_exact_choice(self):
        from nodepilot.supervisor.repair import repair_workflow

        info = json.loads(self.info.read_text())
        info["VAEDecode"] = schema(["IMAGE"], samples="LATENT", vae="VAE")
        info["Latent"] = schema(["LATENT"])
        self.info.write_text(json.dumps(info))
        self.create("Latent", "VAEDecode")
        original = self.path.read_bytes()
        args = dict(workflow_path=str(self.path), object_info_path=str(self.info))
        self.assertFalse(repair_workflow(**args)["node_options"])
        plan = repair_workflow(**args, allow_remove=True)
        choice = plan["node_options"][0]["choice"]
        self.assertEqual(choice, dict(action="remove_isolated", node_id="2"))
        args.update(base_hash=plan["revision"], apply=True)
        with self.assertRaises(WorkflowError):
            repair_workflow(**args, choices=[choice])
        with self.assertRaises(WorkflowError):
            repair_workflow(**args, allow_remove=True, choices=[dict(choice, node_id="1")])
        saved = repair_workflow(**args, allow_remove=True, choices=[choice])
        self.assertEqual(saved["operations"], [dict(op="remove_node", node_id="2")])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(len(json.loads(Path(saved["output_path"]).read_text())["nodes"]), 1)
        linked = self.check(apply=True)
        check = repair_workflow(linked["output_path"], object_info_path=str(self.info), allow_remove=True)
        self.assertFalse(check["node_options"])

    def test_agent_repair_fallback_and_rejection(self):
        import asyncio
        from unittest.mock import AsyncMock, Mock
        from mcp import types
        from nodepilot.tools.supervisor import plan_comfyui_repair

        self.create("Loader", "Prompt", "Prompt", "Sampler")
        ctx = Mock()
        ctx.session.create_message = AsyncMock()
        ctx.session.check_client_capability.return_value = False

        def plan():
            return asyncio.run(plan_comfyui_repair(ctx, str(self.path), str(self.info)))

        fallback = plan()
        self.assertEqual(fallback["decision"], "client_required")
        ctx.session.create_message.assert_not_awaited()
        ctx.session.check_client_capability.return_value = True
        choice = fallback["options"][0]["choice"]
        for content, expected in [
            ("[]", "abstained"), ("invalid", "rejected"),
            (json.dumps([dict(choice, slot=99)]), "rejected"),
            (json.dumps([choice, choice]), "rejected"),
            (json.dumps([dict(choice, op="remove_node")]), "rejected"),
        ]:
            ctx.session.create_message.return_value = Mock(
                content=types.TextContent(type="text", text=content))
            result = plan()
            self.assertEqual(result["decision"], expected)
            self.assertIsNone(result["output_path"])

    def test_supervisor_discards_partial_repair(self):
        from nodepilot.supervisor.repair import repair_workflow

        self.create("Loader", "Prompt", "Prompt", "Sampler")
        original = self.path.read_bytes()
        result = repair_workflow(str(self.path), apply=True, object_info_path=str(self.info))
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["applied_count"], 0)
        self.assertEqual({e["field"] for e in result["errors"]}, {"positive", "negative"})
        self.assertEqual({f["category"] for f in result["review"]["findings"]}, {"connections"})
        self.assertEqual(original, self.path.read_bytes())
        self.assertFalse(self.path.with_suffix(".repaired.json").exists())

    def test_partial_repair_preserves_ambiguous_inputs(self):
        self.create("Loader", "Prompt", "Prompt", "Sampler")
        original = self.path.read_bytes()
        plan = self.check()
        self.assertEqual((plan["missing_count"], plan["proposed_count"]), (5, 3))
        self.assertEqual([g["reason"] for g in plan["gaps"]].count("multiple_candidates"), 2)
        self.assertFalse(self.path.with_suffix(".edited.json").exists())
        result = self.check(apply=True, base_hash=plan["revision"])
        self.assertEqual(result["remaining_count"], 2)
        review = review_workflow_result("connections", result)
        self.assertEqual({i["field"] for i in review["findings"]}, {"positive", "negative"})
        self.assertEqual(review["findings"][0]["recovery"]["target"], "connection_agent")
        self.assertEqual(self.path.read_bytes(), original)
        links = json.loads(Path(result["output_path"]).read_text())["links"]
        self.assertIn([1, 1, 4, 0, "MODEL"], [link[1:] for link in links])
        with self.assertRaises(WorkflowError):
            self.check(apply=True)
        with self.assertRaises(WorkflowError):
            self.check(apply=True, base_hash="stale")

    def test_single_prompt_is_not_both_roles(self):
        self.create("Prompt", "Sampler")
        plan = self.check(apply=True)
        self.assertIsNone(plan["output_path"])
        self.assertEqual([g["reason"] for g in plan["gaps"]],
                         ["no_candidate", "no_candidate", "check_role", "check_role"])

    def test_joint_cycle(self):
        self.create("Pass", "Pass")
        result = self.check(apply=True)
        self.assertEqual([g["reason"] for g in result["gaps"]], ["cycle_risk"] * 2)
        self.assertIsNone(result["output_path"])

    def test_downstream_source_excluded(self):
        self.create("Pass", "Pass")
        apply_workflow_patch(self.path, [dict(op="connect", node_id="2", field="image",
                                             source_id="1", slot=0)],
                             object_info_path=self.info, out_path=self.path, overwrite=True, draft=True)
        self.assertEqual(self.check()["gaps"][0]["candidates"], [])

    def test_union_and_shared_roles(self):
        self.create("Image", "Pair", "Union")
        result = self.check()
        self.assertEqual(result["proposed_count"], 0)
        self.assertEqual(result["gaps"][0]["reason"], "check_role")
        self.assertEqual(result["gaps"][-1]["candidates"][0]["match"], "union")

    def test_wildcard(self):
        self.create("Any", "Pass")
        self.assertEqual(self.check()["gaps"][0]["reason"], "non_exact_type")
