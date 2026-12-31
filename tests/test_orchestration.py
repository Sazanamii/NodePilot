import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from mcp.server.fastmcp.exceptions import ToolError
from nodepilot.mcp_server import create_server


def schema():
    def node(outputs, **inputs):
        return dict(output=outputs, input={"required": {
            key: [value] for key, value in inputs.items()}})
    return {
        "CheckpointLoaderSimple": node(["MODEL", "CLIP", "VAE"], ckpt_name=["base_sdxl"]),
        "CLIPTextEncode": node(["CONDITIONING"], clip="CLIP", text="STRING"),
        "StringConcatenate": node(["STRING"], string_a="STRING", string_b="STRING", delimiter="STRING"),
        "EmptyLatentImage": node(["LATENT"], width="INT", height="INT", batch_size="INT"),
        "KSampler": node(["LATENT"], model="MODEL", positive="CONDITIONING",
                         negative="CONDITIONING", latent_image="LATENT", seed="INT",
                         steps="INT", cfg="FLOAT", sampler_name="STRING", scheduler="STRING", denoise="FLOAT"),
        "VAEDecode": node(["IMAGE"], samples="LATENT", vae="VAE"),
        "SaveImage": node([], images="IMAGE", filename_prefix="STRING"),
    }


class Pipeline(unittest.IsolatedAsyncioTestCase):
    async def test_build(self):
        for mode in ("full", "compact"):
            for rollout in ("off", "observe", "enforce"):
                with self.subTest(mode=mode, rollout=rollout):
                    await self.run_flow(mode, rollout)

    async def run_flow(self, mode, rollout):
        with TemporaryDirectory() as root, patch.dict(os.environ, {
            "NODEPILOT_TOOL_MODE": mode, "NODEPILOT_ORCHESTRATION": "strict"
        }), patch("nodepilot.tools.discovery.get_comfyui_inventory", return_value={}):
            cfg = Path(root) / "runtime.yaml"
            cfg.write_text(Path("runtime.yaml").read_text(encoding="utf8").replace('"off"', f'"{rollout}"'),
                           encoding="utf8")
            os.environ["NODEPILOT_RUNTIME_PATH"] = str(cfg)
            server = create_server()
            output = Path(root) / "flowers.json"
            path = Path(root) / "schema.json"
            path.write_text(json.dumps(schema()))
            goal = "春天花田的少女，只搭建工作流，不用实际跑"
            async def call(**args):
                response = await server.call_tool("nodepilot_start", {"goal": goal, **args})
                return response[1] if isinstance(response, tuple) else json.loads(response[0].text)
            with self.assertRaises(ToolError):
                await server.call_tool("compose_sdxl_workflow", {})
            if mode == "compact":
                response = await server.call_tool("nodepilot_call", {"name":"compose_sdxl_workflow"})
                self.assertIn("tool_unavailable", str(response))
            first = await call()
            self.assertEqual(first["stage"], "waiting_user")
            task = first["task_id"]
            async def step(action, **extra):
                return await call(flow=dict(task_id=task, action=action, **extra))
            self.assertFalse((await step("build", workflow_path=str(output)))["can_build"])
            self.assertFalse(output.exists())
            reply = await call(flow=dict(task_id=task, action="answer"), clarification={
                "answers": {"theme":"spring", "composition":"full body", "color":"green", "lighting":"sunlight"}})
            self.assertEqual(reply["stage"], "confirmed", reply)
            self.assertIsNone(reply["next_tool"])
            planned = await step("plan", plan=dict(checkpoint="base_sdxl", object_info_path=str(path),
                                                    intent={"subject":"girl"}))
            self.assertTrue(planned["can_build"], planned)
            self.assertFalse(output.exists())
            built = await step("build", workflow_path=str(output), seed=42)
            self.assertEqual(built["stage"], "completed", built)
            self.assertTrue(built["validation"]["valid"])
            self.assertIn("nodes", json.loads(output.read_text(encoding="utf8")))
            self.assertIn("capabilities", [e["tool"] for e in built["trace"]])
            self.assertIn("error", await step("build", workflow_path=str(output)))
            self.assertEqual((await step("status"))["original_goal"], goal)

    async def test_cancel_and_isolation(self):
        with patch.dict(os.environ, {"NODEPILOT_ORCHESTRATION": "strict",
                                    "NODEPILOT_TOOL_MODE": "full"}):
            server = create_server()
        goal = "搭建花田少女工作流"

        async def request(**args):
            result = await server.call_tool("nodepilot_start", {"goal": goal, **args})
            return result[1] if isinstance(result, tuple) else json.loads(result[0].text)

        a, b = await request(), await request()
        self.assertNotEqual(a["task_id"], b["task_id"])
        first = {"task_id": a["task_id"], "action": "answer"}
        self.assertIn("error", await request(goal="其他任务", flow=first))
        self.assertIn("error", await request(flow=first, clarification={"round": 2}))
        self.assertIn("error", await request(clarification={"answers": {"theme": "fake"}}))
        first["action"] = "cancel"
        self.assertEqual((await request(flow=first))["stage"], "cancelled")
        self.assertEqual((await request(flow={"task_id": b["task_id"], "action":"status"}))["stage"],
                         "waiting_user")
