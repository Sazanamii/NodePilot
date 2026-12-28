import asyncio
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from nodepilot import mcp_server
from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.execution.outcomes import digest
from nodepilot.tools.catalog import ENTRY_TOOLS, parse_tool_mode, schema_id
from nodepilot.tools.compact import attach_catalog, compact_class, register_entries
from nodepilot.tools.features import Features, ImageQuality, Optimization

ROOT = Path(__file__).resolve().parents[1]
GRAPH = ROOT / "examples/jk-v-sign-baseline.json"
FEATURES = ROOT / "features.yaml"
CONFIG = ROOT / "runtime.yaml"


def payload(result):
    if isinstance(result, tuple):
        return result[1]
    if isinstance(result, list):
        return json.loads(result[0].text)
    if hasattr(result, "structuredContent") and result.structuredContent is not None:
        return result.structuredContent
    if hasattr(result, "content"):
        return json.loads(result.content[0].text)
    return result


def size(tool):
    item = dict(name=tool.name, description=tool.description, inputSchema=tool.inputSchema)
    return len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def compact_server(tmp, mode="compact", rollout="off", features_path=None):
    cfg = tmp / "runtime.yaml"
    cfg.write_text(
        CONFIG.read_text(encoding="utf8").replace('"off"', f'"{rollout}"'),
        encoding="utf8",
    )
    env = {
        "NODEPILOT_TOOL_MODE": mode,
        "NODEPILOT_RUNTIME_PATH": str(cfg),
        "NODEPILOT_FEATURES_PATH": str(features_path or FEATURES),
    }
    with patch.dict(os.environ, env, clear=False):
        return mcp_server.create_server()


class CompactCatalogTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_mode_parsing(self):
        self.assertEqual(parse_tool_mode("full"), "full")
        self.assertEqual(parse_tool_mode("compact"), "compact")
        for bad in ("", "FULL", "tiny", "full "):
            with self.assertRaises(ValueError):
                parse_tool_mode(bad)
        with patch.dict(os.environ, {"NODEPILOT_TOOL_MODE": "bad"}, clear=False):
            with self.assertRaisesRegex(ValueError, "NODEPILOT_TOOL_MODE"):
                mcp_server.create_server()

    async def test_visibility_bytes_and_schema_consistency(self):
        full = compact_server(self.root, "full")
        compact = compact_server(self.root, "compact")
        full_tools = await full.list_tools()
        compact_tools = await compact.list_tools()
        self.assertEqual(len(full_tools), 54)
        # The entry now includes an optional typed clarification envelope.
        self.assertLessEqual(sum(size(tool) for tool in full_tools), 60022 + 2048)
        self.assertEqual(
            [tool.name for tool in compact_tools],
            ["nodepilot_start", "nodepilot_search", "nodepilot_describe", "nodepilot_call"],
        )
        self.assertLessEqual(sum(size(tool) for tool in compact_tools) * 5,
                             sum(size(tool) for tool in full_tools))
        catalog = compact.catalog
        self.assertEqual(catalog.count, 53)
        self.assertEqual(len(catalog.names), 53)
        full_business = {tool.name: tool for tool in full_tools if tool.name not in ENTRY_TOOLS}
        self.assertEqual(set(full_business), set(catalog.names))
        for name, tool in full_business.items():
            entry = catalog.get(name)
            self.assertNotEqual(entry.operation, "unknown", name)
            self.assertEqual(entry.description, tool.description, name)
            self.assertEqual(entry.input_schema, tool.inputSchema, name)

    async def test_search_describe_call_and_errors(self):
        server = compact_server(self.root, "compact")
        tools = await server.list_tools()
        self.assertEqual(len(tools), 4)

        exact = payload(await server.call_tool("nodepilot_search", {"query": "get_comfyui_workflow"}))
        self.assertEqual(exact["items"][0]["name"], "get_comfyui_workflow")
        page = payload(await server.call_tool("nodepilot_search", {"query": "workflow", "limit": 2}))
        self.assertLessEqual(len(page["items"]), 2)
        self.assertEqual(page["next_offset"], 2)
        second = payload(await server.call_tool(
            "nodepilot_search", {"query": "workflow", "limit": 50, "offset": 2}
        ))
        self.assertEqual(second["limit"], 10)
        self.assertNotEqual(page["items"], second["items"])
        chinese = payload(await server.call_tool("nodepilot_search", {"query": "插入 lora"}))
        self.assertEqual(chinese["items"][0]["name"], "insert_comfyui_lora")
        self.assertEqual(payload(await server.call_tool("nodepilot_search", {"query": ""}))["code"],
                         "invalid_arguments")

        described = payload(await server.call_tool("nodepilot_describe", {"name": "get_comfyui_workflow"}))
        self.assertEqual(described["input_schema"]["required"], ["workflow_path"])
        self.assertIn("inputSchema", described)
        self.assertTrue(described["previewable"])
        self.assertEqual(described["catalog_id"], server.catalog.version)
        batch = payload(await server.call_tool("nodepilot_describe", {"name": "batch_generate_comfyui"}))
        self.assertTrue(batch["previewable"])
        submit = payload(await server.call_tool("nodepilot_describe", {"name": "submit_comfyui_workflow"}))
        self.assertFalse(submit["previewable"])
        self.assertEqual(payload(await server.call_tool("nodepilot_describe", {"name": "missing"}))["code"],
                         "tool_unavailable")
        self.assertEqual(payload(await server.call_tool("nodepilot_describe", {"name": "nodepilot_call"}))["code"],
                         "tool_unavailable")

        called = payload(await server.call_tool(
            "nodepilot_call",
            {"name": "get_comfyui_workflow", "arguments": {"workflow_path": str(GRAPH)}},
        ))
        self.assertIn("revision", called)
        stale = payload(await server.call_tool(
            "nodepilot_call",
            {"name": "get_comfyui_workflow", "arguments": {"workflow_path": str(self.root / "missing.json")},
             "catalog_id": "stale"},
        ))
        self.assertEqual(stale["code"], "catalog_changed")
        invalid = payload(await server.call_tool(
            "nodepilot_call",
            {"name": "get_comfyui_workflow", "arguments": {}, "catalog_id": server.catalog.version},
        ))
        self.assertEqual(invalid["code"], "invalid_arguments")
        self.assertEqual(invalid["field"], "workflow_path")
        for name in ("nodepilot_call", "nodepilot_search", "missing.tool"):
            recursive = payload(await server.call_tool("nodepilot_call", {"name": name, "arguments": {}}))
            self.assertEqual(recursive["code"], "tool_unavailable")
        with self.assertRaisesRegex(ToolError, "tool_unavailable"):
            await server.call_tool("get_comfyui_workflow", {"workflow_path": str(GRAPH)})

    async def test_sdk_decodes_serialized_arrays_before_validation(self):
        from mcp.server.fastmcp import FastMCP

        def inspect_nodes(node_ids: list[str]) -> dict:
            return {"ids": node_ids}

        full = FastMCP("full")
        compact = compact_class(FastMCP)("compact")
        for server in (full, compact):
            server.add_tool(inspect_nodes)
        attach_catalog(compact, "compact")
        register_entries(compact)
        args = {"node_ids": '["2"]'}
        expected = payload(await full.call_tool("inspect_nodes", dict(args)))
        actual = payload(await compact.call_tool("nodepilot_call", {
            "name": "inspect_nodes", "arguments": dict(args),
        }))
        self.assertEqual(actual, expected)
        self.assertEqual(actual["ids"], ["2"])

    async def test_disabled_tools_never_enter_catalog(self):
        features = FEATURES.read_text(encoding="utf8")
        features = features.replace("workflow_planner: true", "workflow_planner: false")
        features = features.replace("lora_training: true", "lora_training: false")
        path = self.root / "features.yaml"
        path.write_text(features, encoding="utf8")
        compact = compact_server(self.root, "compact", features_path=path)
        full = compact_server(self.root, "full", features_path=path)
        hidden = {"plan_comfyui_workflow", "plan_lora_training", "start_lora_training"}
        self.assertFalse(hidden & set(compact.catalog.names))
        full_names = {tool.name for tool in await full.list_tools()}
        self.assertFalse(hidden & full_names)
        for name in hidden:
            self.assertEqual(payload(await compact.call_tool(
                "nodepilot_call", {"name": name, "arguments": {}}
            ))["code"], "tool_unavailable")
            self.assertEqual(payload(await compact.call_tool(
                "nodepilot_describe", {"name": name}
            ))["code"], "tool_unavailable")
        result = payload(await compact.call_tool("nodepilot_search", {"query": "plan lora"}))
        self.assertFalse({item["name"] for item in result["items"]} & hidden)
        with self.assertRaises(Exception):
            await compact.call_tool("plan_comfyui_workflow", {"goal": "x"})

    async def test_compact_start_next_call_and_versions(self):
        compact = compact_server(self.root, "compact")
        full = compact_server(self.root, "full")
        with patch("nodepilot.tools.discovery.get_comfyui_inventory", return_value={"status": "mock"}):
            start = payload(await compact.call_tool("nodepilot_start", {"goal": "只搭建动漫工作流"}))
            complete = payload(await compact.call_tool("nodepilot_start", {"goal": "查模型"}))
            full_start = payload(await full.call_tool("nodepilot_start", {"goal": "只搭建动漫工作流"}))
        compact_tools = await compact.list_tools()
        full_tools = await full.list_tools()
        self.assertEqual(start["tool_count"], 4)
        self.assertEqual(start["schema_id"], schema_id(compact_tools))
        self.assertEqual(start["catalog_id"], compact.catalog.version)
        self.assertEqual(start["catalog_count"], 53)
        self.assertEqual(start["next_tool"], "compose_sdxl_workflow")
        self.assertEqual(start["next_call"]["name"], "nodepilot_describe")
        self.assertEqual(start["next_call"]["arguments"], {"name": "compose_sdxl_workflow"})
        self.assertEqual(start["next_call"]["required"], ["workflow_path", "checkpoint", "subject"])
        self.assertNotIn("inputSchema", json.dumps(start))
        self.assertEqual(complete["route_status"], "complete")
        self.assertEqual(complete["completed"], ["get_comfyui_inventory"])
        self.assertNotIn("next_call", complete)
        self.assertEqual(full_start["tool_count"], 54)
        self.assertEqual(full_start["schema_id"], schema_id(full_tools))
        self.assertNotIn("next_call", full_start)
        self.assertNotEqual(start["catalog_id"], full_start["catalog_id"])

    async def test_runtime_compact_meters_business_call_once(self):
        from nodepilot.tools.runtime import RuntimeMCP

        settings = YamlConfigLoader().load(str(CONFIG)).model_copy(update={"rollout": "enforce"})
        telemetry = settings.telemetry.model_copy(update={"enabled": True})
        settings = settings.model_copy(update={"telemetry": telemetry})
        server = compact_class(RuntimeMCP)(settings, self.root)
        calls = []

        @server.tool(name="submit_comfyui_workflow")
        def submit(workflow_path: str) -> dict:
            calls.append(workflow_path)
            return {"submitted": True, "prompt_id": "p"}

        attach_catalog(server, "compact")
        register_entries(server)
        server.ready()
        args = {"name": "submit_comfyui_workflow", "arguments": {"workflow_path": "x"}}
        with patch.object(server, "metadata", return_value={"task_id": "t", "action_id": "a"}):
            first = payload(await server.call_tool("nodepilot_call", args))
            self.assertTrue(first["submitted"])
            with self.assertRaises(Exception) as caught:
                await server.call_tool("nodepilot_call", args)
            self.assertIn("already_recorded", str(caught.exception))
        self.assertEqual(calls, ["x"])
        summary = server.stats.summarize("t")
        self.assertEqual(summary["calls"], 1)
        outcomes = server.ledger.outcomes(digest("t"))
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0].state, "success")

    async def test_cancellation_propagates_and_server_remains_usable(self):
        from nodepilot.tools.runtime import RuntimeMCP

        settings = YamlConfigLoader().load(str(CONFIG)).model_copy(update={"rollout": "enforce"})
        server = compact_class(RuntimeMCP)(settings, self.root)
        started = asyncio.Event()
        observations = []

        @server.tool(name="submit_comfyui_workflow")
        async def submit(workflow_path: str) -> dict:
            started.set()
            try:
                await asyncio.sleep(10)
            except BaseException as exc:
                observations.append(type(exc).__name__)
                raise
            return {"submitted": True, "prompt_id": "p"}

        @server.tool(name="get_comfyui_workflow")
        def read(workflow_path: str) -> dict:
            return {"revision": "ok"}

        attach_catalog(server, "compact")
        register_entries(server)
        server.ready()
        with patch.object(server, "metadata", return_value={"task_id": "t", "action_id": "a"}):
            task = asyncio.create_task(server.call_tool(
                "nodepilot_call",
                {"name": "submit_comfyui_workflow", "arguments": {"workflow_path": "x"}},
            ))
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            result = payload(await server.call_tool(
                "nodepilot_call",
                {"name": "get_comfyui_workflow", "arguments": {"workflow_path": "x"}},
            ))
            self.assertEqual(result["revision"], "ok")
        self.assertTrue(observations)
        outcomes = server.ledger.outcomes(digest("t"))
        self.assertEqual(outcomes[0].state, "failed")

    async def test_direct_compact_definition_equals_full(self):
        full = compact_server(self.root, "full")
        compact = compact_server(self.root, "compact")
        full_tools = await full.list_tools()
        for tool in await compact.list_tools():
            if tool.name == "nodepilot_start":
                continue
            self.assertTrue(tool.description)
            self.assertIsInstance(tool.inputSchema, dict)
        self.assertEqual(
            {tool.name for tool in full_tools} - set(ENTRY_TOOLS),
            set(compact.catalog.names),
        )


class CompactContextTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_and_sampling_survive_forwarding(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(ROOT / "tests/compact_fake_server.py")],
            cwd=str(ROOT),
            env=env,
        )
        progress = []

        async def on_progress(value, total, message):
            progress.append((value, total, message))

        async def sampling(context, params):
            return types.CreateMessageResult(
                role="assistant",
                content=types.TextContent(type="text", text="sampled:" + params.messages[0].content.text),
                model="fake",
                stopReason="endTurn",
            )

        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, sampling_callback=sampling) as session:
                await session.initialize()
                result = await session.call_tool(
                    "nodepilot_call",
                    {"name": "progress_echo", "arguments": {"text": "hi"}},
                    progress_callback=on_progress,
                )
                self.assertFalse(result.isError, result.content)
                self.assertEqual(result.structuredContent["echo"], "hi")
                self.assertEqual(progress, [(1, 2, "half"), (2, 2, "done")])
                sampled = await session.call_tool(
                    "nodepilot_call",
                    {"name": "sample_echo", "arguments": {"text": "hello"}},
                )
                self.assertFalse(sampled.isError, sampled.content)
                self.assertEqual(sampled.structuredContent, {"status": "sampled", "text": "sampled:hello"})


class StdioMatrix(unittest.IsolatedAsyncioTestCase):
    async def test_full_compact_rollout_matrix(self):
        for rollout in ("off", "observe", "enforce"):
            for mode in ("full", "compact"):
                with self.subTest(rollout=rollout, mode=mode):
                    with tempfile.TemporaryDirectory() as tmp:
                        tmp = Path(tmp)
                        cfg = tmp / "runtime.yaml"
                        cfg.write_text(
                            CONFIG.read_text(encoding="utf8").replace('"off"', f'"{rollout}"'),
                            encoding="utf8",
                        )
                        env = dict(
                            os.environ,
                            PYTHONPATH=str(ROOT / "src"),
                            NODEPILOT_RUNTIME_PATH=str(cfg),
                            NODEPILOT_FEATURES_PATH=str(FEATURES),
                            NODEPILOT_TOOL_MODE=mode,
                        )
                        params = StdioServerParameters(
                            command=sys.executable,
                            args=["-m", "nodepilot.mcp_server"],
                            cwd=str(tmp),
                            env=env,
                        )
                        async with stdio_client(params) as (read, write):
                            async with ClientSession(read, write) as session:
                                init = await session.initialize()
                                self.assertEqual("Compact tool mode" in (init.instructions or ""),
                                                 mode == "compact")
                                listed = await session.list_tools()
                                names = [tool.name for tool in listed.tools]
                                if mode == "full":
                                    self.assertEqual(len(names), 54)
                                    result = await session.call_tool(
                                        "get_comfyui_workflow", {"workflow_path": str(GRAPH)}
                                    )
                                    self.assertFalse(result.isError, result.content)
                                    self.assertIn("revision", result.structuredContent)
                                else:
                                    self.assertEqual(names, [
                                        "nodepilot_start", "nodepilot_search",
                                        "nodepilot_describe", "nodepilot_call",
                                    ])
                                    search = await session.call_tool(
                                        "nodepilot_search", {"query": "workflow"}
                                    )
                                    self.assertFalse(search.isError, search.content)
                                    self.assertTrue(search.structuredContent["items"])
                                    described = await session.call_tool(
                                        "nodepilot_describe", {"name": "get_comfyui_workflow"}
                                    )
                                    self.assertEqual(
                                        described.structuredContent["input_schema"]["required"],
                                        ["workflow_path"],
                                    )
                                    result = await session.call_tool(
                                        "nodepilot_call",
                                        {
                                            "name": "get_comfyui_workflow",
                                            "arguments": {"workflow_path": str(GRAPH)},
                                        },
                                        meta={"nodepilot": {"task_id": "t", "action_id": "a"}},
                                    )
                                    self.assertFalse(result.isError, result.content)
                                    self.assertIn("revision", result.structuredContent)
                                    hidden = await session.call_tool(
                                        "get_comfyui_workflow", {"workflow_path": str(GRAPH)}
                                    )
                                    self.assertTrue(hidden.isError)
                                    self.assertIn(
                                        "tool_unavailable",
                                        " ".join(getattr(item, "text", "") for item in hidden.content),
                                    )
                                runtime_dir = tmp / ".nodepilot" / "runtime"
                                self.assertEqual((runtime_dir / "ledger.db").exists(),
                                                 rollout == "enforce")
