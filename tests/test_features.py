import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from mcp.server.fastmcp import FastMCP

from nodepilot.tools import register_tools
from nodepilot.tools.features import Features, load_features


def registered(**options):
    server = FastMCP("test")
    register_tools(server, Features(**options))
    return {tool.name for tool in asyncio.run(server.list_tools())}


class FeaturesTest(unittest.TestCase):
    def setUp(self):
        folder = Path("build", uuid4().hex).resolve()
        folder.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, folder)
        self.config = folder / "features.yaml"

    def test_batch_dependencies(self):
        name = "batch_generate_comfyui"
        self.assertIn(name, registered())
        for options in (dict(execution=False), dict(canvas_bridge=False),
                        dict(batch_generation={"enabled": False}), dict(batch_generation={"canvas": False})):
            self.assertNotIn(name, registered(**options))

    def test_quality_dependencies(self):
        quality = {"vision_review": True}
        optimize = {"enabled": True, "auto_regenerate": True}
        tools = registered(image_quality=quality, optimization=optimize)
        self.assertTrue({"review_comfyui_image", "inspect_comfyui_images", "get_optimization_history",
                         "optimize_comfyui_workflow"} <= tools)
        for changes in ({"enabled": False}, {"vision_review": False}, {"python_check": False}):
            tools = registered(image_quality={**quality, **changes}, optimization=optimize)
            self.assertNotIn("optimize_comfyui_workflow", tools)
        self.assertNotIn("optimize_comfyui_workflow", registered(
            image_quality=quality, optimization=optimize, execution=False))
        tools = registered(optimization={"enabled": True}, image_quality={"enabled": False})
        self.assertIn("get_optimization_history", tools)
        self.assertNotIn("inspect_comfyui_images", tools)
        self.assertNotIn("review_comfyui_image", tools)

    def test_independent_tool_groups(self):
        cases = dict(inventory="get_comfyui_inventory", workflow_planner="plan_comfyui_workflow",
                     workflow_editor="apply_comfyui_workflow_patch", dependencies="lock_comfyui_dependencies",
                     canvas_bridge="patch_comfyui_canvas", lora_training="start_lora_training",
                     execution="submit_comfyui_workflow", supervisor="review_workflow_result")
        for group, name in cases.items():
            with self.subTest(group=group):
                remaining = registered(**{group: False})
                self.assertNotIn(name, remaining)
                self.assertTrue(set(cases.values()) - {name} <= remaining)

    def test_invalid_config_fails_closed(self):
        with patch.dict(os.environ, NODEPILOT_FEATURES_PATH=str(self.config)):
            with self.assertRaises(ValueError):
                load_features()
            for bad in ("", "features: {execution: 'false'}", "features: {typo: true}",
                        "features: {execution: true, execution: false}", "features: {image_quality: {typo: true}}"):
                self.config.write_text(bad)
                with self.assertRaises(ValueError):
                    load_features()

    def test_stdio_disabled_tools_are_unavailable(self):
        self.config.write_text("features: {}")
        with subprocess.Popen(
            [sys.executable, "-m", "nodepilot.mcp_server"],
            env={**os.environ, "NODEPILOT_FEATURES_PATH": str(self.config)},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        ) as process:
            def rpc(method, params, index=None):
                request = dict(jsonrpc="2.0", method=method, params=params)
                if index:
                    request["id"] = index
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                if index:
                    return json.loads(process.stdout.readline())["result"]

            rpc("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                   clientInfo=dict(name="test", version="1")), 1)
            rpc("notifications/initialized", {})
            tools = {t["name"] for t in rpc("tools/list", {}, 2)["tools"]}
            self.assertTrue({"inspect_comfyui_images", "submit_comfyui_workflow"} <= tools)
            for i, name in enumerate(("review_comfyui_image", "optimize_comfyui_workflow",
                                      "get_optimization_history"), 3):
                self.assertNotIn(name, tools)
                response = rpc("tools/call", dict(name=name, arguments={}), i)
                self.assertTrue(response["isError"])
                self.assertIn("unknown tool", response["content"][0]["text"].lower())
