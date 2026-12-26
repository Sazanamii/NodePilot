"""Run with ComfyUI's Python to exercise the extension routes without starting ComfyUI."""

import asyncio
import runpy
import sys
from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer


async def main():
    calls = []
    socket = SimpleNamespace(get_extra_info=lambda name: ("127.0.0.1", 4000))
    routes = web.RouteTableDef()
    server = SimpleNamespace(routes=routes, sockets={"first": socket, "second": socket})
    sys.modules["server"] = SimpleNamespace(PromptServer=SimpleNamespace(instance=server))
    runpy.run_path("src/nodepilot/workflow/canvas_bridge/custom_nodes/nodepilot_bridge/__init__.py")
    app = web.Application()
    app.add_routes(routes)
    async with TestClient(TestServer(app)) as client:
        url = "/nodepilot/canvas"
        headers = {"X-NodePilot": "1"}
        browser = dict(headers, Origin=str(client.make_url("/")).rstrip("/"))

        async def send(event, data, sid):
            calls.append((sid, data["action"]))
            if sid == "second":
                response = await client.post("/nodepilot/reply", headers=browser,
                    json=dict(tab="page", nonce=data["nonce"], token="one", canvas={}))
                assert response.status == 200

        server.send_json = send
        assert (await client.post(url, headers=browser, json={"action":"read"})).status == 403
        assert (await client.post(url, headers=headers, json={"action":"read"})).status == 200
        body = dict(action="apply", tab="page", token="one", canvas={})
        assert (await client.post(url, headers=headers, json=body)).status == 200
        assert (await client.post(url, headers=headers, json=body)).status == 409
        assert calls == [("first","read"), ("second","read"), ("second","apply")]

        body.update(action="queue", count=0)
        assert (await client.post(url, headers=headers, json=body)).status == 400
        assert (await client.post(url, headers=headers, json={"action":"read"})).status == 200
        body.update(count=50)
        assert (await client.post(url, headers=headers, json=body)).status == 200
        assert calls[-1] == ("second", "queue")
        assert (await client.post(url, headers=headers, json=body)).status == 409


asyncio.run(main())
