"""Opt-in end-to-end test on a disposable, visible, empty ComfyUI tab."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from nodepilot.workflow.execution.client import _request


def exercise(process, tab, schema):
    sequence = 0

    def rpc(method, params, notify=False):
        nonlocal sequence
        sequence += 1
        request = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            request["id"] = sequence
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        if not notify:
            response = json.loads(process.stdout.readline())
            assert response["id"] == sequence, response
            return response["result"]

    rpc("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                           clientInfo=dict(name="live-canvas-test", version="1")))
    rpc("notifications/initialized", {}, True)

    def call(name, **args):
        return rpc("tools/call", dict(name=name, arguments=dict(tab=tab, **args)))

    def read(**args):
        response = call("get_comfyui_canvas", **args)
        assert not response.get("isError"), response
        return response["structuredContent"]

    initial = read()
    if initial["node_count"] or initial["tab"] != tab:
        raise RuntimeError("Select an empty, disposable browser tab")
    patch = "patch_comfyui_canvas"
    common = dict(object_info_path=str(schema), draft=True)
    create = dict(**common, base_hash=initial["revision"], operations=[
        dict(op="add_node", node_id="1", class_type="EmptyLatentImage",
             inputs=dict(width=768, height=512, batch_size=1)),
        dict(op="add_node", node_id="2", class_type="KSampler",
             inputs=dict(latent_image=["1", 0]))])
    preview = call(patch, **create)["structuredContent"]
    assert preview["status"] == "preview", preview
    assert read()["revision"] == initial["revision"]
    created = call(patch, apply=True, **create)["structuredContent"]
    assert created["status"] == "applied", created
    target = read(node_id="2")
    assert target["pending_seeds"] == [["2", "seed"]], target
    assert target["revision"] == created["output_revision"]
    stale = call(patch, apply=True, **create)
    assert stale.get("isError"), stale
    assert read()["revision"] == target["revision"]
    edited = call(patch, **common, apply=True, base_hash=target["revision"], operations=[
        dict(op="set_parameters", node_id="2", values={"steps": 28}),
        dict(op="set_seeds", seed=42)])["structuredContent"]
    assert edited["status"] == "applied", edited
    final = read(node_id="2")
    node = final["nodes"][0]
    assert node["parameters"]["steps"] == 28 and node["parameters"]["seed"] == 42
    assert node["control_after_generate"] == "fixed" and not final["pending_seeds"]
    assert node["connections"]["latent_image"] == ["1", 0]
    assert Path(edited["backup_path"]).is_file()
    assert final["revision"] == edited["output_revision"]
    restore = dict(base_hash=final["revision"], backup_id=edited["backup_id"], object_info_path=str(schema))
    plan = call("restore_comfyui_canvas", **restore)["structuredContent"]
    assert plan["status"] == "preview", plan
    assert call("restore_comfyui_canvas", **restore, backup_revision="stale", apply=True).get("isError")
    assert read()["revision"] == final["revision"]
    restored = call("restore_comfyui_canvas", **restore, backup_revision=plan["backup_revision"],
                    apply=True)["structuredContent"]
    assert restored["status"] == "applied", restored
    state = read(node_id="2")
    assert state["pending_seeds"] == target["pending_seeds"]
    assert state["nodes"] == target["nodes"]
    assert Path(restored["backup_path"]).is_file()
    print("Live MCP canvas edit and restore passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tab", required=True)
    args = parser.parse_args()
    if not args.tab.strip() or not __debug__:
        parser.error("Provide a disposable tab and enable assertions")
    schema = Path("build", f"live-schema-{uuid4().hex}.json").resolve()
    schema.parent.mkdir(parents=True, exist_ok=True)
    schema.write_text(json.dumps(_request("/object_info")), encoding="utf8")
    try:
        with subprocess.Popen([sys.executable, "-m", "nodepilot.mcp_server"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                              text=True, encoding="utf8") as process:
            try:
                exercise(process, args.tab, schema)
            finally:
                process.stdin.close()
    finally:
        schema.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
