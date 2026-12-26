import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4
import shutil

from mcp import types

from nodepilot.tools.planner import plan_comfyui_workflow
from nodepilot.workflow.planner import Intent, plan_sdxl_workflow


class PlannerTest(unittest.TestCase):
    def test_safetensors_metadata_and_conflicts(self):
        from nodepilot.workflow.planner.assets import match_assets
        from nodepilot.workflow.workflow_editor.registry import NodeRegistry

        root = Path("build", uuid4().hex).resolve()
        folder = root / "models" / "loras"
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, root)
        names = ["portrait.safetensors", "sdxl_fake.safetensors", "unknown.safetensors"]
        for name, family in zip(names, ["sdxl_base_v1-0", "sd_v1-5", ""]):
            header = json.dumps({"__metadata__": {"ss_base_model_version": family}}).encode()
            (folder / name).write_bytes(len(header).to_bytes(8, "little") + header)
        registry = NodeRegistry({"LoraLoader": {"input": {"required": {"lora_name": [names]}}}}, "test")
        inventory = dict(comfyui_root=str(root), snapshot_state="reused", generated_at="test",
                         models=dict(base_models=[], loras=["loras/" + name for name in names]))
        with patch.object(NodeRegistry, "load", return_value=registry), patch(
            "nodepilot.workflow.planner.assets.query_comfyui_info", return_value=inventory
        ):
            def find(hint):
                return match_assets({"lora": None}, {"lora": hint}, None)["matches"]["lora"]

            self.assertEqual(find("portrait")["selected"], names[0])
            self.assertEqual(find("portrait")["candidates"][0]["evidence"], "metadata")
            self.assertEqual(find("sdxl_fake")["count"], 0)
            self.assertIsNone(find("unknown")["selected"])
            self.assertIsNone(find("absent")["selected"])

    def test_client_fallback_and_rejected_decisions(self):
        ctx = Mock()
        ctx.session.create_message = AsyncMock()
        ctx.session.check_client_capability.return_value = False
        result = asyncio.run(plan_comfyui_workflow(ctx, "森林人像"))
        self.assertEqual(result["status"], "client_required")
        ctx.session.create_message.assert_not_awaited()
        ctx.session.check_client_capability.return_value = True
        for extra in ({"workflow_path": "overwrite.json"}, {"seed": 123},
                      {"use_pose": "no"}, {"refine_scale": 9}, {"operations": []}):
            content = json.dumps(dict(subject="portrait", **extra))
            ctx.session.create_message.return_value = Mock(content=types.TextContent(type="text", text=content))
            result = asyncio.run(plan_comfyui_workflow(ctx, "森林人像"))
            self.assertEqual(result["status"], "rejected")

    def test_unavailable_features_and_missing_assets(self):
        intent = Intent(subject="portrait", use_pose=True, unsupported=["inpainting"])
        result = plan_sdxl_workflow(intent)
        self.assertEqual(result["status"], "needs_input")
        self.assertEqual(result["missing_assets"], ["checkpoint", "pose_image", "pose_model"])
        self.assertEqual(result["unsupported"], ["inpainting"])
        self.assertNotIn("arguments", result)

    def test_invalid_agent_parameter_blocks_plan(self):
        intent = Intent(subject="portrait", agent_params={"batch_size": 100})
        result = plan_sdxl_workflow(intent, checkpoint="model")
        self.assertEqual(result["status"], "blocked")
        self.assertNotIn("arguments", result)
