import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from websockets.asyncio.server import serve

from nodepilot.workflow.execution.progress import wait_for_job


class ProgressTest(unittest.IsolatedAsyncioTestCase):
    async def test_parallel_subscriptions_filter_other_jobs(self):
        ids = [str(uuid4()), str(uuid4())]

        async def handler(ws):
            await ws.send(b"binary preview")
            await ws.send("broken")
            for index, key in enumerate(ids):
                event = dict(type="progress", data=dict(prompt_id=key, node=str(index), value=3, max=7))
                await ws.send(json.dumps(event))
                await ws.send(json.dumps(event))
            for key in ids:
                await ws.send(json.dumps(dict(type="executing", data=dict(prompt_id=key, node=None))))

        async def wait(key, node):
            updates = AsyncMock()
            poll = Mock(side_effect=[dict(state="running", prompt_id=key),
                                     dict(state="success", outputs={"saved": True})])
            result = await wait_for_job(key, 5, updates, poll=poll)
            self.assertEqual(result["state"], "success")
            self.assertTrue(result["outputs"]["saved"])
            updates.assert_awaited_once_with(dict(event="progress", node_id=node, value=3, total=7))
            self.assertEqual(poll.call_count, 2)

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            with patch.dict(os.environ, COMFYUI_URL=f"http://127.0.0.1:{port}"):
                await asyncio.gather(wait(ids[0], "0"), wait(ids[1], "1"))

    async def test_connection_failure_falls_back_to_history(self):
        poll = Mock(side_effect=[dict(state="pending"), dict(state="error", errors=["failed"])])
        with patch("nodepilot.workflow.execution.progress.connect", new=AsyncMock(side_effect=OSError)),                 patch("nodepilot.workflow.execution.progress.asyncio.sleep", new=AsyncMock()):
            result = await wait_for_job(str(uuid4()), 10, poll=poll)
        self.assertEqual(result["errors"], ["failed"])
        self.assertEqual(poll.call_count, 2)
