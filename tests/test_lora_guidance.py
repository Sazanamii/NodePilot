import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from mcp import types

from nodepilot.tools.planner import plan_comfyui_workflow
from nodepilot.workflow.parameters import lora
from nodepilot.workflow.planner.plan import Intent, plan_sdxl_workflow


class BuiltinProfilesTest(unittest.TestCase):
    def test_builtin_profiles(self):
        data = lora.catalog()
        files = {entry["file"]: entry["weight"] for entry in data["headers"].values()}
        self.assertEqual(set(files.values()), set(data["weights"]))
        self.assertEqual(files["wencheng_v1.safetensors"], files["wencheng_v1-step00001500.safetensors"])
        for name, digest in files.items():
            card = data["weights"][digest]
            self.assertIn(card["model"], card["tested"])
            if name.startswith("wencheng"):
                self.assertEqual(card["clip"], 0)


class LoraGuidanceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "models/loras/sample.safetensors"
        self.path.parent.mkdir(parents=True)
        data = json.dumps(
            {
                "__metadata__": {
                    "ss_network_dim": "16",
                    "ss_network_alpha": "8.0",
                    "ss_steps": "1250",
                    "ss_epoch": "24",
                    "ss_sd_model_name": "private/base.safetensors",
                    "ss_training_comment": "INJECT_UNTRUSTED",
                    "ss_base_model_version": "sdxl_base_v1-0",
                },
                "lora_unet_in.alpha": {},
            }
        ).encode()
        self.path.write_bytes(len(data).to_bytes(8, "little") + data)
        info = lora.read_lora(self.path)
        self.profiles = {
            "checkpoint": "base.safetensors",
            "headers": {
                info["header_sha256"]: {"weight": "w", "size": info["size"], "file": self.path.name}
            },
            "weights": {
                "w": {
                    "model": 0.65,
                    "clip": 0,
                    "trigger": "optional",
                    "note": "tested locally",
                    "tested": [0.65, 1.0],
                }
            },
        }
        self.enterContext(patch.object(lora, "catalog", return_value=self.profiles))
        self.enterContext(patch.dict(os.environ, COMFYUI_ROOT=str(self.root)))

    def test_header_and_default(self):
        info = lora.read_lora(self.path)
        self.assertEqual((info["dim"], info["alpha"], info["steps"]), (16, 8, 1250))
        self.assertEqual(info["trained_on"], "base.safetensors")
        self.assertEqual(info["components"], ("unet",))
        card = lora.local_guide(self.path.name, "base.safetensors")
        self.assertEqual(lora.strengths(card, None, None, default=0.8), (0.65, 0))
        self.assertEqual(lora.strengths(card, 0, 0.1, default=0.8), (0, 0.1))
        self.assertEqual(lora.strengths(card, 0.7, None, default=0.8), (0.7, 0.7))
        self.assertEqual(lora.strengths(None, None, None, default=1), (1, 1))
        self.assertIsNone(lora.local_guide(self.path.name, "other.safetensors"))
        self.assertIsNone(lora.local_guide("../sample.safetensors", "base.safetensors"))
        self.assertNotIn("INJECT_UNTRUSTED", str(info))
        self.path.write_bytes((999999999).to_bytes(8, "little"))
        self.assertIsNone(lora.read_lora(self.path))

    def test_inventory_is_scoped(self):
        source = dict(comfyui_root=str(self.root), models=dict(loras=["loras/sample.safetensors"]))
        result = lora.with_lora_settings(source)
        self.assertNotIn("lora_settings", source)
        self.assertEqual(result["lora_settings"]["files"][self.path.name]["strength_clip"], 0)
        self.assertNotIn(
            "lora_settings", lora.with_lora_settings(dict(source, models={"loras": []}))
        )

    def test_planner_injects_only_curated_note(self):
        ctx = Mock()
        ctx.session.check_client_capability.return_value = True
        ctx.session.create_message = AsyncMock(
            return_value=SimpleNamespace(
                content=types.TextContent(
                    type="text", text='{"subject":"portrait","use_lora":true}'
                )
            )
        )
        card = lora.guidance(lora.read_lora(self.path))
        preview = dict(success=True, lora_guide=card)
        with patch("nodepilot.workflow.planner.plan.compose_sdxl_workflow", return_value=preview):
            result = asyncio.run(
                plan_comfyui_workflow(
                    ctx, "portrait", lora=self.path.name, checkpoint="base.safetensors"
                )
            )
            explicit = plan_sdxl_workflow(
                Intent(subject="portrait", use_lora=True, lora_strength=0.9),
                checkpoint="base.safetensors",
                lora=self.path.name,
            )
        prompt = ctx.session.create_message.await_args.kwargs["system_prompt"]
        self.assertIn("tested locally", prompt)
        self.assertNotIn("INJECT_UNTRUSTED", prompt)
        self.assertEqual(result["arguments"]["lora_strength"], 0.65)
        self.assertEqual(result["arguments"]["lora_clip_strength"], 0)
        self.assertEqual(explicit["arguments"]["lora_strength"], 0.9)
