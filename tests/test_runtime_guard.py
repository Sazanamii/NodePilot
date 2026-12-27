import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from nodepilot.runtime.config import YamlConfigLoader
from nodepilot.runtime.execution.guard import before_submit, consume_prompt_permit
from nodepilot.runtime.hooks import sample
from nodepilot.tools.runtime import RuntimeMCP, digest


class Boundaries(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(__file__).resolve().parents[1] / "runtime.yaml"
        settings = YamlConfigLoader().load(str(config)).model_copy(update={"rollout": "enforce"})
        self.server = RuntimeMCP(settings, Path(tmp.name))
        self.meta = {"task_id": "t"}
        self.server.metadata = lambda: self.meta

    async def test_composed(self):
        calls = []

        @self.server.tool(name="diagnose_comfyui_stages")
        def diagnose(execute: bool, nodes: int) -> dict:
            before_submit("probe", nodes=nodes)
            consume_prompt_permit()
            calls.append(nodes)
            return {"submitted": True, "prompt_id": "p"}

        @self.server.tool(name="plan_comfyui_diagnostic_repair")
        def repair(execute: bool) -> dict:
            raise AssertionError("should not submit")

        self.server.ready()
        args = {"execute": True, "nodes": 2}
        self.meta["build_only"] = True
        for tool, params in [
            ("diagnose_comfyui_stages", args),
            ("plan_comfyui_diagnostic_repair", {"execute": True}),
        ]:
            with self.assertRaisesRegex(Exception, "build_only"):
                await self.server.call_tool(tool, params)
        self.meta.clear()
        self.meta["task_id"] = "t"
        with self.assertRaisesRegex(Exception, "variants"):
            await self.server.call_tool("plan_comfyui_diagnostic_repair", {"execute": True})
        with self.assertRaisesRegex(Exception, "probe_nodes"):
            await self.server.call_tool("diagnose_comfyui_stages", dict(args, nodes=9))
        await self.server.call_tool("diagnose_comfyui_stages", args)
        with self.assertRaisesRegex(Exception, "probe_runs"):
            await self.server.call_tool("diagnose_comfyui_stages", args)
        self.assertEqual(calls, [2])

    async def test_unknown_vs_preflight(self):
        @self.server.tool(name="probe_comfyui_workflow")
        def probe(execute: bool, sent: bool) -> dict:
            if sent:
                before_submit("probe", nodes=1)
            raise OSError("mock error")

        self.server.ready()
        for sent in (False, True):
            with self.assertRaisesRegex(Exception, "mock error"):
                await self.server.call_tool("probe_comfyui_workflow", dict(execute=True, sent=sent))
            self.assertEqual(self.server.ledger.remaining(digest("t"))["probe_runs"], int(not sent))
        outcomes = self.server.ledger.outcomes(digest("t"))
        self.assertEqual([o.state for o in outcomes], ["failed", "unknown"])

    async def test_no_unreserved_prompt(self):
        @self.server.tool()
        def nested() -> dict:
            consume_prompt_permit()
            return {}

        self.server.ready()
        with self.assertRaisesRegex(Exception, "unreserved_submission"):
            await self.server.call_tool("nested", {})

    async def test_automatic_sampling_stops(self):
        session = SimpleNamespace(create_message=AsyncMock())

        @self.server.tool(name="optimize_comfyui_workflow")
        async def optimize(execute: bool) -> dict:
            await sample(session, messages=[])
            return {"status": "accepted"}

        self.server.ready()
        await self.server.call_tool("optimize_comfyui_workflow", {"execute": True})
        with self.assertRaisesRegex(Exception, "goal_met"):
            await self.server.call_tool("optimize_comfyui_workflow", {"execute": True})
        self.assertEqual(session.create_message.await_count, 1)

    async def test_device_seconds_are_separate(self):
        from nodepilot.runtime.execution.timing import execution_duration
        from nodepilot.workflow.execution.jobs import get_job
        from unittest.mock import patch
        from uuid import uuid4

        pid = str(uuid4())
        status = {
            "status_str": "success",
            "messages": [
                ["execution_start", {"timestamp": 400}],
                ["execution_success", {"timestamp": 1800}],
            ],
        }
        self.assertEqual(execution_duration(status), 1400)
        self.server.gpu_meter = SimpleNamespace(estimate=lambda *_: 120, measured=lambda _: 0.75)

        @self.server.tool(name="submit_comfyui_workflow")
        def submit() -> dict:
            before_submit("prompt")
            consume_prompt_permit()
            return {"submitted": True, "prompt_id": pid}

        self.server.add_tool(get_job, name="get_comfyui_job")
        self.server.ready()
        self.meta["action_id"] = "send"
        await self.server.call_tool("submit_comfyui_workflow", {})
        self.assertEqual(self.server.ledger.remaining(digest("t"))["gpu_seconds"], 480)
        self.meta.pop("action_id")
        with patch(
            "nodepilot.workflow.execution.jobs._request", return_value={pid: {"status": status}}
        ):
            for _ in range(2):
                await self.server.call_tool("get_comfyui_job", {"prompt_id": pid})
        receipt = self.server.ledger.receipt(digest("t"), digest("send") + ":execute")
        self.assertEqual(receipt.gpu_seconds, 0.75)
        self.assertEqual(receipt.execution_ms, 1400)
        self.assertEqual(self.server.ledger.remaining(digest("t"))["gpu_seconds"], 599)
        self.server.gpu_meter.estimate = lambda *_: None
        with self.assertRaisesRegex(Exception, "gpu_estimate_unknown"):
            await self.server.call_tool("submit_comfyui_workflow", {})

    def test_missing_or_duplicate_batch_round(self):
        from nodepilot.runtime.execution.outcomes import confirmation

        job = {"state": "success", "prompt_id": "p"}
        for jobs in ([job], [job, job], [job, {"state": "success"}]):
            self.assertIsNone(
                confirmation(
                    "get_comfyui_batch_status", {"batch_id": "batch", "requested": 2, "jobs": jobs}
                )
            )
