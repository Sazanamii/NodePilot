import subprocess
import json
import os
import shutil
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from uuid import uuid4

class AutomationTest(unittest.TestCase):
    def test_stdio(self):
        directory = Path("build", uuid4().hex).resolve()
        directory.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, directory)
        job = str(uuid4())
        prompts = []

        class Handler(BaseHTTPRequestHandler):
            def respond(self, value):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_POST(self):
                if self.path != "/prompt":
                    return self.send_error(404)
                prompts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.respond({"prompt_id": job})

            def do_GET(self):
                if self.path == "/history/" + job:
                    self.respond({job: {"status": {"status_str": "success", "completed": True},
                                        "outputs": {"5": {}}}})
                else:
                    self.send_error(404)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        schema = directory / "schema.json"

        def node(outputs, **inputs):
            return {"output": outputs, "input": {"required": {
                k: [v] if isinstance(v, str) else v for k, v in inputs.items()}}}

        schema.write_text(json.dumps({
            "Loader": node(["MODEL", "CLIP"]),
            "Sampler": node(["IMAGE"], model="MODEL", steps=["INT", {"min": 1}]),
        }))
        path = directory / "train.json"
        common = dict(workflow_path=str(path), object_info_path=str(schema))

        with subprocess.Popen(
            [sys.executable, "-m", "nodepilot.mcp_server"],
            env={**os.environ, "COMFYUI_URL": url},
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf8",
        ) as process:
            self.addCleanup(process.kill)

            def rpc(method, params, notify=False):
                request = dict(jsonrpc="2.0", method=method, params=params)
                if not notify:
                    request["id"] = uuid4().hex
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                if not notify:
                    response = json.loads(process.stdout.readline())
                    self.assertIn("result", response)
                    return response["result"]

            rpc("initialize", dict(protocolVersion="2025-06-18", capabilities={},
                                   clientInfo=dict(name="test", version="1")))
            rpc("notifications/initialized", {}, True)

            def call(name, **kw):
                result = rpc("tools/call", dict(name=name, arguments=kw))
                self.assertFalse(result.get("isError"), result)
                return result["structuredContent"]

            recipes = call("list_lora_templates")
            self.assertIn("templates", recipes)
            built = call("apply_comfyui_workflow_patch", **common, create=True, operations=[
                dict(op="add_node", node_id="1", class_type="Loader", inputs={}),
                dict(op="add_node", node_id="4", class_type="Sampler",
                     inputs={"model": ["1", 0], "steps": 10})])
            self.assertTrue(built["success"], built)
            canvas = json.loads(path.read_text(encoding="utf8"))
            self.assertEqual(canvas["version"], 0.4)
            self.assertEqual(canvas["links"], [[1, 1, 0, 4, 0, "MODEL"]])
            self.assertEqual(canvas["nodes"][0]["outputs"][0]["links"], [1])
            self.assertEqual(canvas["nodes"][1]["inputs"][0]["link"], 1)
            patch = "apply_comfyui_workflow_patch"
            link = dict(op="connect", node_id="4", field="model", source_id="1", slot=0)
            for change, code in [
                (dict(link, source_id="4"), "cycle"),
                (dict(link, source_id="9"), "missing_source"),
                (dict(link, slot=8), "invalid_slot"),
                (dict(link, slot=1), "link_type"),
                (dict(op="disconnect", node_id="4", field="model"), "missing_input"),
                (dict(op="remove_node", node_id="1"), "missing_source"),
                (dict(op="set_parameters", node_id="4", values={"model": 1}), "connection_overwrite"),
            ]:
                failed = call(patch, **common, operations=[change])
                self.assertIn(code, [e["code"] for e in failed["errors"]])
                if code == "invalid_slot":
                    review = call("review_workflow_result", workflow="workflow_editor", result=failed)
                    self.assertEqual(review["findings"][0]["recovery"]["target"], "connection_agent")
                    stopped = call("review_workflow_result", workflow="workflow_editor",
                                   result=failed, retry_count=3)
                    self.assertEqual(stopped["status"], "manual")
                self.assertFalse((directory / "train.edited.json").exists())
            edited = call(patch, **common, base_hash=built["revision"], operations=[
                dict(op="disconnect", node_id="4", field="model"), link,
                dict(op="set_parameters", node_id="4", values={"steps": 42})])
            self.assertTrue(edited["success"])
            common["workflow_path"] = edited["output_path"]
            submitted = call("submit_comfyui_workflow", **common, base_hash=edited["revision"])
            self.assertEqual(submitted["prompt_id"], job)
            self.assertEqual(prompts[0]["extra_data"]["extra_pnginfo"]["workflow"],
                             json.loads(Path(edited["output_path"]).read_text(encoding="utf8")))
            self.assertEqual(prompts[0]["prompt"]["4"]["inputs"]["steps"], 42)
            result = call("get_comfyui_job", prompt_id=job)
            self.assertEqual(result["state"], "success")

