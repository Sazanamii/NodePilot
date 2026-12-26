"""Copy with web/ to ComfyUI/custom_nodes/nodepilot_bridge. Local access only."""

import asyncio
import ipaddress
import secrets
from urllib.parse import urlsplit

from aiohttp import web
from server import PromptServer

NODE_CLASS_MAPPINGS = {}
WEB_DIRECTORY = "./web"
_pending = {}


def local(address):
    try:
        return address == "localhost" or ipaddress.ip_address(address).is_loopback
    except ValueError:
        return False


def check(request):
    if (not local(request.remote) or not local(urlsplit("//" + request.host).hostname)
            or request.headers.get("X-NodePilot") != "1"):
        raise web.HTTPForbidden()


@PromptServer.instance.routes.post("/nodepilot/canvas")
async def command(request):
    check(request)
    if request.headers.get("Origin"):
        raise web.HTTPForbidden()
    body = await request.json()
    if body.get("action") != "read":
        raise web.HTTPBadRequest()
    server = PromptServer.instance
    peers = [sid for sid, ws in list(server.sockets.items())
             if (peer := ws.get_extra_info("peername")) and local(peer[0])]
    if not peers:
        raise web.HTTPConflict(text="No local ComfyUI browser connected")
    nonce = secrets.token_hex(16)
    future = asyncio.get_running_loop().create_future()
    _pending[nonce] = future
    try:
        for sid in peers:
            await server.send_json("nodepilot.canvas", dict(body, nonce=nonce), sid)
        return web.json_response(await asyncio.wait_for(future, 8))
    except asyncio.TimeoutError:
        raise web.HTTPGatewayTimeout(text="No visible ComfyUI tab with NodePilot enabled")
    finally:
        _pending.pop(nonce, None)


@PromptServer.instance.routes.post("/nodepilot/reply")
async def reply(request):
    check(request)
    if urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden()
    body = await request.json()
    future = _pending.get(body.pop("nonce", None))
    if future and not future.done():
        future.set_result(body)
    return web.json_response({})
