import base64
from io import BytesIO
from PIL import Image, PngImagePlugin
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
        failed_job = str(uuid4())

        class Handler(BaseHTTPRequestHandler):
            def respond(self, value, status=200):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(value).encode())

            def do_POST(self):
                if self.path == "/nodepilot/canvas":
                    data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    if self.headers.get("X-NodePilot") != "1":
                        return self.send_error(403)
                    if data["action"] == "queue":
                        queues.append(data)
                        return self.respond(dict(tab="tab-test", queued=data["count"]))
                    if data["action"] == "apply":
                        if data["token"] != "snapshot":
                            return self.send_error(409)
                        live.update(data["canvas"])
                    return self.respond(dict(tab="tab-test", canvas=live, token="snapshot", nativeBatch=True))
                if self.path != "/prompt":
                    return self.send_error(404)
                prompts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if len(prompts) == 2:
                    issue = dict(type="value_not_in_list", message="Not available",
                                 extra_info=dict(input_name="ckpt_name", received_value="private"))
                    return self.respond(dict(error={}, node_errors={"1": dict(errors=[issue])}), 400)
                self.respond({"prompt_id": job})

            def do_GET(self):
                if self.path == "/history/" + failed_job:
                    error = dict(node_id="4", node_type="Sampler", exception_type="torch.OutOfMemoryError",
                                 current_inputs={"private": 1}, traceback=["private"])
                    status = dict(status_str="error", completed=False, messages=[["execution_error", error]])
                    return self.respond({failed_job: dict(status=status)})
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
            "LoadImage": node(["IMAGE", "MASK"], image=[["pose.png"]]),
            "OpenposePreprocessor": node(["IMAGE"], image="IMAGE"),
            "ControlNetLoader": node(["CONTROL_NET"], control_net_name=[["pose.safetensors"]]),
            "ControlNetApplyAdvanced": node(["CONDITIONING", "CONDITIONING"],
                positive="CONDITIONING", negative="CONDITIONING", image="IMAGE",
                control_net="CONTROL_NET", strength="FLOAT", start_percent="FLOAT", end_percent="FLOAT"),
            "LoraLoader": node(["MODEL", "CLIP"], model="MODEL", clip="CLIP",
                               lora_name=[["style.safetensors"]], strength_model="FLOAT", strength_clip="FLOAT"),
            "CheckpointLoaderSimple": node(["MODEL", "CLIP", "VAE"], ckpt_name="STRING"),
            "CLIPTextEncode": node(["CONDITIONING"], clip="CLIP", text="STRING"),
            "EmptyLatentImage": node(["LATENT"], width="INT", height="INT", batch_size="INT"),
            "KSampler": node(["LATENT"], model="MODEL", positive="CONDITIONING",
                               negative="CONDITIONING", latent_image="LATENT", seed="INT",
                               steps="INT", cfg="FLOAT", sampler_name="STRING",
                               scheduler="STRING", denoise="FLOAT"),
            "VAEDecode": node(["IMAGE"], samples="LATENT", vae="VAE"),
            "ImageSharpen": node(["IMAGE"], image="IMAGE", alpha="FLOAT"),
            "SaveLatent": node(["LATENT"], samples="LATENT", filename_prefix="STRING"),
            "SaveImage": node([], images="IMAGE", filename_prefix="STRING"),
        }))
        path = directory / "train.json"
        common = dict(workflow_path=str(path), object_info_path=str(schema))

        features = directory / "features.yaml"
        features.write_text("features: {image_quality: {vision_review: true}}", encoding="utf8")
        with subprocess.Popen(
            [sys.executable, "-m", "nodepilot.mcp_server"],
            env={**os.environ, "COMFYUI_INPUT_DIR": str(directory / "input"), "COMFYUI_URL": url, "NODEPILOT_FEATURES_PATH": str(features)},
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
                    if response.get("method") == "sampling/createMessage":
                        data = response["params"]["messages"][0]["content"]["text"]
                        payload = json.loads(data)
                        if payload["goal"] == "check details":
                            content = response["params"]["messages"][1]["content"]
                            self.assertEqual(content["mimeType"], "image/jpeg")
                            raw = base64.b64decode(content["data"])
                            self.assertNotIn(b"secret", raw)
                            self.assertEqual(Image.open(BytesIO(raw)).size, (1024, 512))
                            self.assertNotIn(roles["positive"], payload["controls"])
                            choices = dict(verdict="adjust", findings=["test"], changes=[
                                dict(node_id=roles["sampler"], field="steps", value=42, reason="test")])
                        elif payload["goal"] == "forest with LoRA":
                            self.assertEqual(set(payload), {"goal"})
                            choices = dict(subject="forest", use_lora=True, agent_params={"steps": 30})
                        else:
                            self.assertEqual(payload["goal"], "standard")
                            options = payload["options"]
                            self.assertTrue(all("text" not in item for item in options))
                            choices = [item["choice"] for item in options
                                       if item["choice"].get("source_id") == roles["positive"]
                                       or item["choice"].get("action") == "add_decode"
                                       or "standard" in item.get("sources", [])]
                        reply = dict(role="assistant", model="test",
                                     content=dict(type="text", text=json.dumps(choices)))
                        process.stdin.write(json.dumps(dict(jsonrpc="2.0", id=response["id"],
                                                            result=reply)) + "\n")
                        process.stdin.flush()
                        response = json.loads(process.stdout.readline())
                    self.assertIn("result", response)
                    return response["result"]

            rpc("initialize", dict(protocolVersion="2025-06-18", capabilities=dict(sampling={}),
                                   clientInfo=dict(name="test", version="1")))
            rpc("notifications/initialized", {}, True)

            def call(name, **kw):
                result = rpc("tools/call", dict(name=name, arguments=kw))
                self.assertFalse(result.get("isError"), result)
                return result["structuredContent"]

            planner = "plan_comfyui_workflow"
            design = dict(seed=37, outputs=["initial", "sharpen"], nodes={
                "sharpen": dict(class_type="ImageSharpen", inputs=dict(image=["image", 0], alpha=0.3)),
                "image": dict(class_type="VAEDecode", inputs=dict(samples=["refined", 0])),
                "refined": dict(class_type="KSampler", inputs=dict(
                    positive=["pos", 0], negative=["neg", 0], latent_image=["initial", 0])),
                "initial": dict(class_type="KSampler", inputs=dict(
                    positive=["pos", 0], negative=["neg", 0], latent_image=["size", 0], steps=39)),
                "size": dict(class_type="EmptyLatentImage", inputs=dict(width=896, height=1152)),
                "pos": dict(class_type="CLIPTextEncode", inputs=dict(text="sunlit forest")),
                "neg": dict(class_type="CLIPTextEncode", inputs=dict(text="blur")),
            })
            custom = dict(goal="forest", checkpoint="animagine-xl-4.0-opt.safetensors",
                          graph=design, object_info_path=str(schema))
            planned = call(planner, **custom)
            self.assertEqual(planned["status"], "ready", planned)
            designed_path = directory / "branches.json"
            result = call(planned["tool"], workflow_path=str(designed_path), **planned["arguments"])
            self.assertTrue(result["success"], result)
            saved_graph = json.loads(designed_path.read_text(encoding="utf8"))
            self.assertTrue(saved_graph["groups"])
            samplers = [n["widgets_values"] for n in saved_graph["nodes"] if n["type"] == "KSampler"]
            self.assertEqual([n[0] for n in samplers], [37, 37])
            self.assertIn(39, samplers[0])
            self.assertIn(0.32, samplers[1])
            self.assertEqual(len([n for n in saved_graph["nodes"] if n["type"] == "SaveImage"]), 2)
            design["nodes"]["sharpen"]["inputs"]["image"] = ["initial", 0]
            rejected = call(planner, **custom)
            self.assertEqual(rejected["status"], "blocked")
            self.assertIn("link_type", [error["code"] for error in rejected["errors"]])
            design["nodes"]["sharpen"]["inputs"]["image"] = ["sharpen", 0]
            self.assertIn("Cycle", call(planner, **custom)["reason"])

            pose = json.loads(Path("examples/jk-v-pose.json").read_text())
            pose_plan = call(planner, goal="standing V sign", intent=dict(subject="woman", pose=pose),
                             checkpoint="model", pose_model="pose.safetensors", object_info_path=str(schema))
            self.assertEqual(pose_plan["status"], "ready", pose_plan)
            self.assertFalse((directory / "input").exists())
            posed = directory / "posed.json"
            result = call("compose_sdxl_workflow", workflow_path=str(posed), seed=42, **pose_plan["arguments"])
            self.assertTrue(result["success"], result)
            saved = call("generate_comfyui_pose", description="standing V sign", pose=pose)
            self.assertEqual(saved["pose_image"], result["pose_image"])
            self.assertTrue(Path(saved["path"]).read_bytes().startswith(b"\x89PNG"))
            canvas = json.loads(posed.read_text(encoding="utf8"))
            ids = {n["type"]: n["id"] for n in canvas["nodes"]}
            self.assertNotIn("OpenposePreprocessor", ids)
            self.assertTrue(any(link[1] == ids["LoadImage"] and link[3] == ids["ControlNetApplyAdvanced"]
                                for link in canvas["links"]))
            request = dict(goal="forest with LoRA", checkpoint="model", object_info_path=str(schema))
            chosen = ["style_lora", "native_refinement"]
            strategy = dict(selected=chosen, art_direction={"color": {"state": "locked", "value": "teal"}})
            preview = call(planner, **request, strategy=dict(strategy, preview_only=True))
            self.assertEqual(preview["status"], "preview")
            combo = call(planner, **request, strategy=strategy, intent={"subject": "forest"},
                         lora="style.safetensors")
            self.assertEqual(combo["status"], "ready", combo)
            self.assertEqual(combo["arguments"]["subject"], "forest, teal")
            self.assertTrue({"lora", "refine", "base_output"}.issubset(combo["roles"]))
            self.assertIsNone(combo["output_path"])
            missing = call(planner, **request)
            self.assertEqual(missing["missing_assets"], ["lora"])
            plan = call(planner, **request, lora="style.safetensors", user_params={"steps": 40})
            self.assertEqual(plan["status"], "ready", plan)
            self.assertEqual(plan["sampling"]["sampler"]["values"]["steps"], 40)
            self.assertIn("lora", plan["roles"])
            self.assertIsNone(plan["output_path"])
            self.assertEqual(call(planner, **request, intent=dict(subject="trees", scene="fog"))
                             ["missing_nodes"], ["StringConcatenate"])
            custom = directory / "assets.json"
            registry = json.loads(schema.read_text())
            registry["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"] = [
                "COMBO", {"options": ["flux.safetensors", "base_sdxl.safetensors"]}]
            registry["LoraLoader"]["input"]["required"]["lora_name"] = [
                ["sdxl_forest.safetensors", "sdxl_forest_v2.safetensors"]]
            registry["ControlNetLoader"]["input"]["required"]["control_net_name"] = [
                ["canny_sdxl.safetensors", "OpenPoseXL2.safetensors"]]
            custom.write_text(json.dumps(registry))
            auto = dict(goal="forest", auto_match=True, object_info_path=str(custom))
            intent = dict(subject="trees", use_lora=True, use_pose=True)
            assets = call(planner, **auto, intent=intent)
            self.assertEqual(assets["missing_assets"], ["lora", "pose_image"])
            intent["asset_hints"] = {"lora": "sdxl_forest", "pose_image": "pose.png"}
            ready = call(planner, **auto, intent=intent)
            self.assertEqual(ready["status"], "ready", ready)
            self.assertEqual(ready["arguments"]["checkpoint"], "base_sdxl.safetensors")
            self.assertEqual(ready["arguments"]["pose_model"], "OpenPoseXL2.safetensors")
            self.assertEqual(ready["arguments"]["lora"], "sdxl_forest.safetensors")
            manual = call(planner, **auto, intent=intent, lora="sdxl_forest_v2.safetensors")
            self.assertEqual(manual["arguments"]["lora"], "sdxl_forest_v2.safetensors")
            generated = call(plan["tool"], **plan["arguments"], workflow_path=str(directory / "plan.json"))
            self.assertEqual(generated["roles"], plan["roles"])
            self.assertEqual(generated["pending_seeds"], plan["pending_seeds"])
            deps = dict(workflow_path=generated["output_path"], object_info_path=str(schema))
            lock = call("lock_comfyui_dependencies", **deps)
            self.assertEqual(lock["status"], "created")
            self.assertEqual(lock["references"], 2)
            self.assertEqual(call("verify_comfyui_dependencies", **deps)["status"], "incomplete")
            recipes = call("list_lora_templates")
            self.assertIn("templates", recipes)
            for detail, expected in [(0.0, 7), (0.25, 8)]:
                output = directory / f"subject-{detail}.json"
                built = call("compose_sdxl_workflow", workflow_path=str(output),
                             object_info_path=str(schema), checkpoint="model", subject="forest",
                             detail=detail, seed=42, agent_params={"steps": 30},
                             user_params={"steps": 40})
                self.assertTrue(built["valid"], built)
                roles = built["roles"]
                self.assertEqual(len(roles), expected)
                self.assertEqual("detail" in roles, bool(detail))
                graph = json.loads(output.read_text(encoding="utf8"))
                sampler = next(n for n in graph["nodes"] if n["type"] == "KSampler")
                self.assertEqual(sampler["widgets_values_named"]["steps"], 40)
                self.assertEqual(built["sampling"]["sampler"]["sources"]["steps"], "user")
                source = roles["detail" if detail else "decode"]
                self.assertTrue(any(str(link[1]) == source and str(link[3]) == roles["output"]
                                    for link in graph["links"]))
            live = json.loads(output.read_text(encoding="utf8"))
            snapshot = directory / "snapshot.json"
            current = call("get_comfyui_canvas", out_path=str(snapshot))
            self.assertEqual(current["tab"], "tab-test")
            self.assertEqual(json.loads(snapshot.read_text(encoding="utf8")), live)
            selected = call("get_comfyui_canvas", tab=current["tab"], node_id=roles["sampler"])
            self.assertEqual(selected["nodes"][0]["parameters"]["steps"], 40)
            bridge = dict(tab=current["tab"], base_hash=current["revision"],
                          object_info_path=str(schema), operations=[
                              dict(op="set_parameters", node_id=roles["sampler"], values=dict(steps=35))])
            preview = call("patch_comfyui_canvas", **bridge)
            self.assertEqual(preview["status"], "preview", preview)
            self.assertEqual(live, json.loads(snapshot.read_text(encoding="utf8")))
            applied = call("patch_comfyui_canvas", apply=True, **bridge)
            self.assertEqual(applied["status"], "applied", applied)
            backup = Path(applied["backup_path"])
            self.addCleanup(backup.unlink, missing_ok=True)
            self.assertEqual(json.loads(backup.read_text(encoding="utf8")), json.loads(snapshot.read_text(encoding="utf8")))
            selected = call("get_comfyui_canvas", tab=current["tab"], node_id=roles["sampler"])
            self.assertEqual(selected["nodes"][0]["parameters"]["steps"], 35)
            self.assertEqual(selected["revision"], applied["output_revision"])
            backups = call("list_comfyui_canvas_backups")
            self.assertIn(applied["backup_id"], [b["backup_id"] for b in backups["backups"]])
            restore = dict(tab=current["tab"], base_hash=selected["revision"], backup_id=applied["backup_id"],
                           object_info_path=str(schema))
            plan = call("restore_comfyui_canvas", **restore)
            self.assertEqual(plan["status"], "preview")
            self.assertIn("steps", plan["diff"]["changed"][0]["fields"])
            restored = call("restore_comfyui_canvas", **restore, apply=True, backup_revision=plan["backup_revision"])
            self.addCleanup(Path(restored["backup_path"]).unlink, missing_ok=True)
            self.assertEqual(restored["status"], "applied")
            self.assertEqual(live, json.loads(snapshot.read_text(encoding="utf8")))
            self.assertEqual(restored["output_revision"], current["revision"])
            queues = []
            batch = {k: v for k, v in bridge.items() if k != "operations"}
            batch.update(batch_count=50, batch_size=2, seed_mode="increment")
            plan = call("batch_generate_comfyui", **batch)
            self.assertEqual(plan["status"], "preview", plan)
            self.assertEqual(plan["requested_images"], 100)
            self.assertFalse(queues)
            result = call("batch_generate_comfyui", execute=True, **batch)
            self.addCleanup(Path(result["backup_path"]).unlink, missing_ok=True)
            self.assertEqual(result["queued_rounds"], 50)
            self.assertEqual([q["count"] for q in queues], [50])
            widgets = {n["type"]: n["widgets_values"] for n in queues[0]["canvas"]["nodes"]}
            self.assertEqual(widgets["EmptyLatentImage"][2], 2)
            self.assertEqual(widgets["KSampler"][1], "increment")
            image = directory / "result.png"
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("workflow", "secret")
            Image.new("RGB", (1200, 600), "gray").save(image, pnginfo=metadata)
            local = call("inspect_comfyui_images", image_paths=[str(image)])
            self.assertEqual(local["errors"][0]["code"], "solid_color")
            review_tool = "review_comfyui_image"
            args = dict(image_path=str(image), workflow_path=str(output), goal="check details",
                        object_info_path=str(schema))
            original = output.read_bytes()
            local = call(review_tool, **args)
            self.assertEqual(local["status"], "local")
            preview = call(review_tool, **args, use_vision=True)
            self.assertEqual(preview["status"], "preview", preview)
            self.assertEqual(original, output.read_bytes())
            tuned = call(preview["tool"], **preview["arguments"])
            self.assertTrue(tuned["valid"], tuned)
            self.assertEqual(tuned["changes"][0]["new_value"], 42)
            self.assertEqual(original, output.read_bytes())
            for field, value in [("seed", 9), ("steps", 500), ("filename_prefix", "test")]:
                bad = dict(verdict="adjust", findings=[], changes=[
                    dict(node_id=roles["sampler"], field=field, value=value, reason="test")])
                rejected = call(review_tool, **args, feedback=bad, base_hash=local["revision"])
                self.assertEqual(rejected["status"], "rejected")
                self.assertNotIn("arguments", rejected)
            source = roles["checkpoint"]
            lora = "insert_comfyui_lora"
            base = dict(workflow_path=str(output), object_info_path=str(schema))
            original = output.read_bytes()
            preview = call(lora, **base, source_id=source, lora_name="missing")
            self.assertEqual(preview["status"], "blocked")
            options = dict(**base, source_id=source, lora_name="style.safetensors", strength_model=0.65)
            preview = call(lora, **options)
            self.assertEqual(preview["status"], "preview")
            self.assertEqual(len(preview["operations"]), 4)
            saved = call(lora, **options, apply=True, base_hash=preview["revision"])
            self.assertTrue(saved["valid"], saved)
            enhanced = json.loads(Path(saved["output_path"]).read_text(encoding="utf8"))
            loader = next(n for n in enhanced["nodes"] if n["type"] == "LoraLoader")
            self.assertEqual(loader["widgets_values_named"]["strength_model"], 0.65)
            self.assertEqual(sorted(e[2] for e in enhanced["links"] if e[1] == loader["id"]), [0, 1, 1])
            self.assertTrue(any(str(e[1]) == source and e[2] == 2 and str(e[3]) == roles["decode"]
                                for e in enhanced["links"]))
            self.assertEqual(output.read_bytes(), original)
            cn = "insert_comfyui_controlnet"
            control = dict(workflow_path=saved["output_path"], sampler_id=roles["sampler"],
                           control_net_name="pose.safetensors", image="pose.png", object_info_path=str(schema))
            self.assertEqual(call(cn, **control, preprocessor="canny")["status"], "blocked")
            self.assertEqual(len(call(cn, **control, preprocessor="none")["operations"]), 5)
            preview = call(cn, **control)
            self.assertEqual(preview["status"], "preview")
            result = call(cn, **control, apply=True, base_hash=preview["revision"])
            self.assertTrue(result["valid"], result)
            controlled = json.loads(Path(result["output_path"]).read_text(encoding="utf8"))
            apply_id = next(n["id"] for n in controlled["nodes"] if n["type"] == "ControlNetApplyAdvanced")
            self.assertEqual([(e[2], str(e[3])) for e in controlled["links"] if e[1] == apply_id],
                             [(0, roles["sampler"]), (1, roles["sampler"])])
            self.assertEqual({str(e[1]) for e in controlled["links"] if e[3] == apply_id and e[4] < 2},
                             {roles["positive"], roles["negative"]})
            self.assertEqual([n["pos"] for n in enhanced["nodes"]],
                             [n["pos"] for n in controlled["nodes"][:len(enhanced["nodes"])]])
            ambiguous = directory / "ambiguous.json"
            call("apply_comfyui_workflow_patch", workflow_path=str(output), draft=True,
                 object_info_path=str(schema), out_path=str(ambiguous),
                 operations=[dict(op="disconnect", node_id=roles["sampler"], field="positive"),
                             dict(op="disconnect", node_id=roles["detail"], field="image"),
                             dict(op="remove_node", node_id=roles["decode"])])
            params = dict(workflow_path=str(ambiguous), object_info_path=str(schema))
            graph = json.loads(ambiguous.read_text(encoding="utf8"))
            sampler = next(n for n in graph["nodes"] if n["type"] == "KSampler")
            sampler["widgets_values_named"]["steps"] = "bad"
            ambiguous.write_text(json.dumps(graph), encoding="utf8")
            plan = call("plan_comfyui_repair", goal="standard", **params)
            self.assertEqual(len(plan["choices"]), 3, plan)
            self.assertEqual(plan["decision"], "proposed", plan)
            self.assertIsNone(plan["output_path"])
            fixed = call("repair_comfyui_workflow", **params, apply=True,
                         choices=plan["choices"], base_hash=plan["revision"])
            self.assertEqual(fixed["status"], "saved")
            repaired_graph = json.loads(Path(fixed["output_path"]).read_text(encoding="utf8"))
            decoder = next(n for n in repaired_graph["nodes"] if n["type"] == "VAEDecode")
            self.assertTrue(all(port["link"] is not None for port in decoder["inputs"]))
            self.assertTrue(any(edge[1] == decoder["id"] and str(edge[3]) == roles["detail"]
                                for edge in repaired_graph["links"]))
            widgets = next(n for n in repaired_graph["nodes"] if n["type"] == "KSampler")
            self.assertEqual(widgets["widgets_values_named"]["steps"], 25)
            self.assertEqual(widgets["widgets_values_named"]["seed"], 42)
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
            gap = call(patch, **common, draft=True, out_path=str(directory / "gap.json"),
                       operations=[dict(op="disconnect", node_id="4", field="model")])
            connect = "auto_connect_comfyui_workflow"
            args = dict(workflow_path=gap["output_path"], object_info_path=str(schema))
            preview = call(connect, **args)
            self.assertEqual(preview["proposed_count"], 1)
            self.assertIsNone(preview["output_path"])
            repair = "repair_comfyui_workflow"
            proposal = call(repair, **args)
            self.assertEqual(proposal["status"], "preview")
            saved = call(repair, **args, apply=True, base_hash=proposal["revision"])
            self.assertEqual(saved["status"], "saved")
            self.assertEqual(saved["review"]["status"], "passed")
            self.assertTrue(Path(saved["output_path"]).exists())
            repaired = call(connect, **args, apply=True, base_hash=preview["revision"])
            self.assertEqual(repaired["applied_count"], 1)
            self.assertTrue(repaired["valid"])
            self.assertEqual(json.loads(Path(repaired["output_path"]).read_text())["links"][0][1:],
                             [1, 0, 4, 0, "MODEL"])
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
            strict_schema = directory / "execution-schema.json"
            definitions = json.loads(schema.read_text())
            for definition in definitions.values():
                definition["output_node"] = False
            strict_schema.write_text(json.dumps(definitions))
            strict = dict(common, object_info_path=str(strict_schema))
            check = call("validate_comfyui_workflow", **strict)
            self.assertTrue(check["valid"])
            self.assertFalse(check["can_submit"])
            self.assertEqual(check["blockers"][0]["code"], "no_output")
            self.assertFalse(call("submit_comfyui_workflow", **strict)["submitted"])
            self.assertFalse(prompts)
            definitions["Sampler"]["output_node"] = True
            strict_schema.write_text(json.dumps(definitions))
            self.assertEqual(call("validate_comfyui_workflow", **strict)["output_nodes"], ["4"])
            guard = call("lock_comfyui_dependencies", **common)
            refused = call("submit_comfyui_workflow", **common, lock_path=guard["lock_path"])
            self.assertFalse(refused["submitted"])
            self.assertEqual(refused["dependencies"]["status"], "incomplete")
            self.assertFalse(prompts)
            submitted = call("submit_comfyui_workflow", **common, base_hash=edited["revision"])
            self.assertEqual(submitted["prompt_id"], job)
            self.assertEqual(prompts[0]["extra_data"]["extra_pnginfo"]["workflow"],
                             json.loads(Path(edited["output_path"]).read_text(encoding="utf8")))
            self.assertEqual(prompts[0]["prompt"]["4"]["inputs"]["steps"], 42)
            result = call("get_comfyui_job", prompt_id=job)
            self.assertEqual(result["state"], "success")
            waited = call("wait_comfyui_job", prompt_id=job, timeout_seconds=2)
            self.assertEqual(waited["state"], "success")
            self.assertEqual(waited["outputs"], result["outputs"])
            rejected = call("submit_comfyui_workflow", **common)
            self.assertFalse(rejected["submitted"])
            self.assertNotIn("private", json.dumps(rejected))
            review = call("review_workflow_result", workflow="execution", result=rejected)
            self.assertEqual(review["findings"][0]["recovery"]["target"], "inventory_agent")
            failed = call("get_comfyui_job", prompt_id=failed_job)
            self.assertNotIn("private", json.dumps(failed))
            self.assertEqual(failed["errors"][0]["node_id"], "4")
            review = call("review_workflow_result", workflow="execution", result=failed)
            self.assertEqual(review["findings"][0]["recovery"]["target"], "parameter_agent")
            self.assertEqual(len(prompts), 2)

            original = posed.read_bytes()
            clone = directory / "clone.json"
            call("duplicate_workflow", workflow_path=str(posed), out_path=str(clone))
            graph = json.loads(clone.read_text(encoding="utf8"))
            self.assertNotEqual(graph["id"], json.loads(original)["id"])
            sampler = str(next(n["id"] for n in graph["nodes"] if n["type"] == "KSampler"))
            probe_args = dict(workflow_path=str(clone), object_info_path=str(schema))
            patch = call("apply_comfyui_workflow_patch", **probe_args, operations=[
                dict(op="set_title", node_id=sampler, title="Base"),
                dict(op="move", node_id=sampler, pos=[123, 456]),
                dict(op="set_parameters", node_id=sampler, inputs=dict(control_after_generate="increment")),
                dict(op="add_node", node_id="900", class_type="EmptyLatentImage",
                     title="test", values=dict(width=512, height=512, batch_size=3))])
            self.assertTrue(patch["success"], patch)
            edited_nodes = json.loads(Path(patch["output_path"]).read_bytes())["nodes"]
            ui = next(n for n in edited_nodes if str(n["id"]) == sampler)
            self.assertEqual((ui["title"], ui["pos"], ui["widgets_values"][1]), ("Base", [123,456], "increment"))
            probe_args.update(workflow_path=patch["output_path"], node_ids=[sampler], seed=27, save_latent=True)
            preview = call("probe_comfyui_workflow", **probe_args)
            self.assertEqual(preview["status"], "preview", preview)
            self.assertEqual(len(prompts), 2)
            probe = call("probe_comfyui_workflow", execute=True, **probe_args)
            self.assertTrue(probe["submitted"], probe)
            graph = prompts[-1]["prompt"]
            self.assertNotIn("900", graph)
            self.assertEqual(graph[sampler]["inputs"]["seed"], 27)
            self.assertNotIn("control_after_generate", graph[sampler]["inputs"])
            stage = probe["stages"][sampler]
            self.assertEqual(graph[stage["latent_id"]]["inputs"]["samples"], [sampler, 0])
            self.assertEqual(graph[stage["image_id"]]["class_type"], "SaveImage")
            self.assertEqual(posed.read_bytes(), original)
