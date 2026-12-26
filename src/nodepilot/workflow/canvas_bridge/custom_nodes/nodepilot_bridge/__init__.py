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
_targets = {}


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
    queue = body.get("action") == "queue"
    if queue and (type(body.get("count")) is not int or not 1 <= body["count"] < 2**53):
        raise web.HTTPBadRequest()
    if queue or body.get("action") == "apply":
        if not body.get("tab") or not body.get("token") or not isinstance(body.get("canvas"), dict):
            raise web.HTTPBadRequest()
    elif body.get("action") != "read":
        raise web.HTTPBadRequest()
    server = PromptServer.instance
    peers = [sid for sid, ws in list(server.sockets.items())
             if (peer := ws.get_extra_info("peername")) and local(peer[0])]
    if not peers:
        raise web.HTTPConflict(text="No local ComfyUI browser connected")
    if queue or body["action"] == "apply":
        target = _targets.pop(body["token"], None)
        peers = [sid for sid in peers if target == (sid, body["tab"])]
        if not peers:
            raise web.HTTPConflict(text="Read the canvas again")
    future = asyncio.get_running_loop().create_future()
    nonces = []
    try:
        for sid in peers:
            nonce = secrets.token_hex(16)
            nonces.append(nonce)
            _pending[nonce] = (future, sid)
            await server.send_json("nodepilot.canvas", dict(body, nonce=nonce), sid)
        data, sid = await asyncio.wait_for(future, 120 if queue else 8)
        if body["action"] == "read" and "token" in data:
            if len(_targets) >= 64:
                _targets.pop(next(iter(_targets)))
            _targets[data["token"]] = (sid, data["tab"])
        return web.json_response(data)
    except asyncio.TimeoutError:
        raise web.HTTPGatewayTimeout(text="No visible ComfyUI tab with NodePilot enabled")
    finally:
        for nonce in nonces:
            _pending.pop(nonce, None)


@PromptServer.instance.routes.post("/nodepilot/reply")
async def reply(request):
    check(request)
    if urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden()
    body = await request.json()
    future, sid = _pending.get(body.pop("nonce", None), (None, None))
    if future and not future.done():
        future.set_result((body, sid))
    return web.json_response({})
