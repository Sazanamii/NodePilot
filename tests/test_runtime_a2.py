import asyncio
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.hooks import sample
from nodepilot.tools import register_tools
from nodepilot.tools.runtime import RuntimeMCP, digest, outcome_for
from nodepilot.workflow.errors import WorkflowError

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "runtime.yaml"
GRAPH = ROOT / "examples/jk-v-sign-baseline.json"


class Integration(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = YamlConfigLoader().load(str(CONFIG))

    def server(self, rollout="enforce"):
        settings = self.settings.model_copy(update={"rollout": rollout})
        return RuntimeMCP(settings, self.root)

    async def test_schema(self):
        plain = FastMCP("plain")
        runtime = self.server("observe")
        for server in (plain, runtime):
            register_tools(server)
        runtime.ready()
        self.assertEqual(await plain.list_tools(), await runtime.list_tools())
        args = {"workflow_path": str(GRAPH)}
        self.assertEqual(
            await plain.call_tool("get_comfyui_workflow", args),
            await runtime.call_tool("get_comfyui_workflow", args),
        )
        self.assertFalse(list(self.root.iterdir()))

    async def test_submit_once(self):
        server = self.server()
        calls = []

        @server.tool(name="submit_comfyui_workflow")
        def submit(path: str) -> dict:
            calls.append(path)
            return dict(submitted=True, prompt_id="pid")

        server.ready()
        with patch.object(server, "metadata", return_value=dict(task_id="t", action_id="a")):
            await server.call_tool("submit_comfyui_workflow", {"path": "x"})
            with self.assertRaisesRegex(Exception, "pid"):
                await server.call_tool("submit_comfyui_workflow", {"path": "x"})
            with self.assertRaisesRegex(Exception, "action_conflict"):
                await server.call_tool("submit_comfyui_workflow", {"path": "y"})
        with patch.object(server, "metadata", return_value=dict(build_only=True)):
            with self.assertRaisesRegex(Exception, "build_only"):
                await server.call_tool("submit_comfyui_workflow", {"path": "x"})
        self.assertEqual(calls, ["x"])

    async def test_real_sampling_boundary(self):
        server = self.server()
        session = SimpleNamespace(create_message=AsyncMock(return_value="ok"))

        @server.tool()
        async def vision() -> dict:
            image = SimpleNamespace(content=SimpleNamespace(type="image"))
            await sample(session, messages=[image, image])
            return dict(status="ok")

        server.ready()
        with patch.object(server, "metadata", return_value={"task_id": "t"}):
            await server.call_tool("vision", {})
            with self.assertRaisesRegex(Exception, "vision_reviews"):
                await server.call_tool("vision", {})
        self.assertEqual(session.create_message.await_count, 1)
        left = server.ledger.remaining(digest("t"))
        self.assertEqual(left["llm_decisions"], 1)
        self.assertEqual(left["vision_reviews"], 0)

    async def test_stdio(self):
        cfg = self.root / "runtime.yaml"
        cfg.write_text(
            CONFIG.read_text(encoding="utf8")
            .replace('"off"', "enforce")
            .replace("enabled: false", "enabled: true"),
            encoding="utf8",
        )
        env = dict(os.environ, NODEPILOT_RUNTIME_PATH=str(cfg), PYTHONPATH=str(ROOT / "src"))
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "nodepilot.mcp_server"], cwd=self.root, env=env
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(**meta):
                    result = await session.call_tool(
                        "get_comfyui_workflow",
                        {"workflow_path": str(GRAPH)},
                        meta={"nodepilot": {"task_id": "t", **meta}},
                    )
                    self.assertFalse(result.isError, result.content)
                    return result.structuredContent

                full = await call()
                view = await call(detail="summary")
                self.assertEqual(view["revision"], full["revision"])
                self.assertEqual(view["nodes"]["total"], len(full["nodes"]))
                page = await call(detail_ref=view["detail_ref"], path=["nodes"], offset=5)
                self.assertEqual(page["items"], full["nodes"][5:10])
        import sqlite3
        from contextlib import closing

        with closing(sqlite3.connect(self.root / ".nodepilot/runtime/metrics.db")) as db:
            self.assertEqual(db.execute("SELECT sum(hit) FROM events").fetchone()[0], 1)

    async def test_experiment_partial_and_timeout(self):
        server = self.server()
        calls = []

        @server.tool(name="experiment_comfyui_workflow")
        def experiment(axes: dict, execute: bool) -> dict:
            calls.append(1)
            return dict(
                status="partial",
                batch_id="batch",
                jobs=[dict(state="pending", prompt_id="p"), dict(state="unknown")],
            )

        server.settings = self.settings.model_copy(
            update={"rollout": "enforce", "default_mode": "experiment"}
        )
        server.ready()
        with patch.object(server, "metadata", return_value=dict(task_id="t", action_id="a")):
            args = {"axes": {"a": [1, 2, 3], "b": [4, 5]}, "execute": True}
            await server.call_tool("experiment_comfyui_workflow", args)
            with self.assertRaisesRegex(Exception, "batch"):
                await server.call_tool("experiment_comfyui_workflow", args)
        self.assertEqual(server.ledger.remaining(digest("t"))["variants"], 2)
        with patch.object(server, "metadata", return_value=dict(task_id="t", action_id="b")):
            with self.assertRaisesRegex(Exception, "exhausted"):
                await server.call_tool("experiment_comfyui_workflow", args)
        self.assertEqual(calls, [1])

    async def test_auto_reconcile_from_status(self):
        server = self.server()

        @server.tool(name="experiment_comfyui_workflow")
        def experiment(axes: dict, execute: bool) -> dict:
            return dict(
                status="partial",
                batch_id="batch",
                jobs=[dict(state="pending", prompt_id="p"), dict(state="unknown")],
            )

        @server.tool(name="get_comfyui_batch_status")
        def status(batch_id: str) -> dict:
            return dict(
                batch_id=batch_id,
                requested=1,
                untracked=0,
                jobs=[dict(state="success", prompt_id="p")],
                counts={"success": 1},
            )

        server.settings = self.settings.model_copy(
            update={"rollout": "enforce", "default_mode": "experiment"}
        )
        server.ready()
        args = {"axes": {"a": [1, 2, 3], "b": [4, 5]}, "execute": True}
        with patch.object(server, "metadata", return_value=dict(task_id="t", action_id="a")):
            await server.call_tool("experiment_comfyui_workflow", args)
        receipt = server.ledger.receipt(digest("t"), digest("a") + ":execute")
        self.assertEqual(receipt.outcome.state, "unknown")
        self.assertEqual(server.ledger.remaining(digest("t"))["variants"], 2)
        with patch.object(server, "metadata", return_value=dict(task_id="t")):
            for _ in range(2):
                await server.call_tool("get_comfyui_batch_status", {"batch_id": "batch"})
        self.assertEqual(server.ledger.remaining(digest("t"))["variants"], 7)
        receipt = server.ledger.receipt(digest("t"), digest("a") + ":execute")
        self.assertEqual(receipt.outcome.state, "success")
        self.assertEqual(receipt.outcome.prompt_ids, ("p",))
        self.assertEqual(receipt.actual, {"variants": 1})

    async def test_refresh_repopulates_cache(self):
        server = self.server()
        source = self.root / "flow.json"
        source.write_text("v1", encoding="utf8")
        calls = []

        @server.tool(name="get_comfyui_workflow")
        def read(workflow_path: str, refresh: bool = False) -> dict:
            calls.append(refresh)
            return dict(revision=Path(workflow_path).read_text(encoding="utf8"), status="ok")

        server.ready()
        args = {"workflow_path": str(source)}

        async def revision(options=None):
            result = await server.call_tool("get_comfyui_workflow", options or args)
            return json.loads(result[0].text)["revision"]

        with patch.object(server, "metadata", return_value={"task_id": "t"}):
            self.assertEqual(await revision(), "v1")
            self.assertEqual(await revision(), "v1")
            self.assertEqual(calls, [False])
            source.write_text("v2", encoding="utf8")
            self.assertEqual(await revision(dict(args, refresh=True)), "v2")
            self.assertEqual(calls, [False, True])
            self.assertEqual(await revision(), "v2")
            self.assertEqual(calls, [False, True])

    async def test_acceptance_feedback(self):
        server = self.server()
        telemetry = self.settings.telemetry.model_copy(update={"enabled": True})
        server.settings = server.settings.model_copy(update={"telemetry": telemetry})
        server.stats.settings = telemetry
        calls = []

        @server.tool(name="get_comfyui_job")
        def read(prompt_id: str) -> dict:
            calls.append(prompt_id)
            return dict(prompt_id=prompt_id, state="unknown")

        server.ready()
        with patch.object(server, "metadata", return_value={"task_id": "t", "action_id": "a"}):
            await server.call_tool("get_comfyui_job", {"prompt_id": "p"})
        with patch.object(
            server,
            "metadata",
            return_value={"task_id": "t", "action_id": "a", "accepted": True},
        ):
            await server.call_tool("get_comfyui_job", {"prompt_id": "p"})
        summary = server.stats.summarize("t")
        self.assertEqual(calls, ["p", "p"])
        self.assertEqual(summary["calls"], 1)
        self.assertEqual(summary["feedback_count"], 1)
        self.assertEqual(summary["accepted"], 1)
        bad = SimpleNamespace(
            request_context=SimpleNamespace(
                meta=SimpleNamespace(nodepilot={"task_id": "t", "accepted": 1})
            )
        )
        with patch.object(server, "get_context", return_value=bad):
            with self.assertRaises(WorkflowError):
                server.metadata()

    async def test_sync_tool_does_not_block_loop(self):
        server = self.server()
        started, release = threading.Event(), threading.Event()

        @server.tool(name="slow_sync")
        def slow() -> dict:
            started.set()
            return dict(status="ok", released=release.wait(2))

        @server.tool(name="release_loop")
        async def quick() -> dict:
            release.set()
            return dict(status="ok")

        server.ready()
        task = asyncio.create_task(server.call_tool("slow_sync", {}))
        self.assertTrue(await asyncio.to_thread(started.wait, 2))
        await server.call_tool("release_loop", {})
        result = await task
        self.assertTrue(json.loads(result[0].text)["released"])

    async def test_training_and_probe_limits(self):
        server = self.server()
        calls = []

        @server.tool(name="start_lora_training")
        def train(template: str, output_name: str) -> dict:
            calls.append(template)
            return dict(job_id="j", pid=1, output="o", log="l")

        @server.tool(name="probe_comfyui_workflow")
        def probe(node_ids: list[str], execute: bool = False) -> dict:
            calls.append(len(node_ids))
            return dict(status="blocked", submitted=False)

        server.ready()
        meta = {"task_id": "t", "action_id": "a"}
        with patch.object(server, "metadata", return_value=meta):
            with patch("nodepilot.tools.runtime.training_steps", return_value=1600):
                with self.assertRaisesRegex(Exception, "training_steps"):
                    await server.call_tool(
                        "start_lora_training", {"template": "x", "output_name": "y"}
                    )
            with patch("nodepilot.tools.runtime.training_steps", side_effect=ValueError):
                with self.assertRaisesRegex(Exception, "training_steps_unknown"):
                    await server.call_tool(
                        "start_lora_training", {"template": "x", "output_name": "y"}
                    )
            with self.assertRaisesRegex(Exception, "over_limit:probe_nodes"):
                await server.call_tool(
                    "probe_comfyui_workflow",
                    {"node_ids": [str(i) for i in range(9)], "execute": True},
                )
            await server.call_tool(
                "probe_comfyui_workflow",
                {"node_ids": [str(i) for i in range(8)], "execute": True},
            )
        self.assertEqual(calls, [8])
        self.assertEqual(server.ledger.remaining(digest("t"))["probe_runs"], 1)
        server.settings = self.settings.model_copy(
            update={"rollout": "enforce", "default_mode": "experiment"}
        )
        server.ready()
        with patch.object(server, "metadata", return_value={"task_id": "u", "action_id": "b"}):
            with patch("nodepilot.tools.runtime.training_steps", return_value=1500):
                await server.call_tool(
                    "start_lora_training", {"template": "x", "output_name": "y"}
                )
        self.assertEqual(server.ledger.remaining(digest("u"))["training_steps"], 4500)

    async def test_outcome_mapping(self):
        accepted = outcome_for({"status": "accepted", "revision": "r", "best": {"revision": "b"}})
        self.assertEqual(accepted.state, "success")
        self.assertTrue(accepted.goal_met)
        self.assertEqual(accepted.workflow_revision, "r")
        self.assertEqual(outcome_for({"status": "no_improvement"}).state, "no_improvement")
        self.assertEqual(outcome_for({"status": "repeated_workflow"}).state, "no_improvement")
        self.assertEqual(outcome_for({"status": "timeout"}).state, "unknown")
        self.assertEqual(outcome_for({"status": "disabled"}).state, "cancelled")
        errors = [{"node_id": "7", "field": "cfg", "code": "invalid"}]
        failed = outcome_for({"status": "failed", "errors": errors})
        self.assertEqual(failed.state, "failed")
        self.assertEqual(failed.error_fingerprint, digest("7:cfg:invalid"))
        self.assertEqual(outcome_for({"status": "failed", "reason": "x"}).error_fingerprint, digest("x"))
        self.assertIsNone(outcome_for({"status": "success", "errors": errors}).error_fingerprint)

    async def test_sampling_counts_image_lists(self):
        server = self.server()
        session = SimpleNamespace(create_message=AsyncMock(return_value="ok"))

        @server.tool()
        async def vision() -> dict:
            block = SimpleNamespace(content=SimpleNamespace(type="image"))
            await sample(session, messages=[SimpleNamespace(content=[block.content, block.content])])
            return dict(status="ok")

        server.ready()
        with patch.object(server, "metadata", return_value={"task_id": "t"}):
            await server.call_tool("vision", {})
        self.assertEqual(session.create_message.await_count, 1)
        left = server.ledger.remaining(digest("t"))
        self.assertEqual(left["llm_decisions"], 1)
        self.assertEqual(left["vision_reviews"], 0)

    async def test_blocked_probe(self):
        server = self.server()

        @server.tool(name="probe_comfyui_workflow")
        def probe(execute: bool) -> dict:
            return dict(status="blocked", submitted=False)

        server.ready()
        with patch.object(server, "metadata", return_value=dict(task_id="t")):
            await server.call_tool("probe_comfyui_workflow", {"execute": True})
        self.assertEqual(server.ledger.remaining(digest("t"))["probe_runs"], 1)

    async def test_observe_writes_metrics_only(self):
        server = self.server("observe")
        telemetry = self.settings.telemetry.model_copy(update={"enabled": True})
        server.settings = server.settings.model_copy(update={"telemetry": telemetry})
        server.stats.settings = telemetry
        calls = []

        @server.tool(name="submit_comfyui_workflow")
        def submit() -> dict:
            calls.append(1)
            return {"prompt_id": "mock"}

        server.ready()
        with patch.object(
            server, "metadata", return_value={"task_id": "shadow", "build_only": True}
        ):
            await server.call_tool("submit_comfyui_workflow", {})
        self.assertEqual(calls, [1])
        self.assertEqual(server.stats.summarize("shadow")["would_block"], 1)
        self.assertFalse((self.root / "ledger.db").exists())
