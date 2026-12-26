import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock

from mcp import types

from nodepilot.tools.planner import plan_comfyui_workflow
from nodepilot.workflow.planner import Intent, plan_sdxl_workflow


class PlannerTest(unittest.TestCase):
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
