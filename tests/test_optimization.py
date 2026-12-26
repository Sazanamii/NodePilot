import asyncio
import json
import shutil
from unittest.mock import AsyncMock, Mock, patch

from mcp import types
from nodepilot.tools.quality import optimize_comfyui_workflow
from nodepilot.workflow.workflow_editor import apply_workflow_patch
import unittest
from pathlib import Path
from uuid import uuid4

from PIL import Image

from nodepilot.workflow.errors import WorkflowError
from nodepilot.workflow.optimization.history import RunHistory, get_optimization_history
from nodepilot.workflow.workflow_editor.document import WorkflowDocument


class OptimizationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path("build", uuid4().hex).resolve()
        self.root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.root)
        self.run = str(self.root / "run")
        self.image = self.root / "result.png"
        Image.new("RGB", (32, 32), "red").save(self.image)

    def test_history_preserves_best_and_limit(self):
        doc = WorkflowDocument(self.root / "original.json", {})
        history = RunHistory(self.run, 2, "portrait")
        history.begin(doc)
        history.capture([self.image])
        history.compare("current")
        Image.new("RGB", (32, 32), "blue").save(self.image)
        doc.canvas["revision"] += 1
        history.begin(doc)
        history.capture([self.image])
        history.compare("tie")
        result = get_optimization_history(self.run)
        self.assertEqual(result["best"]["index"], 1)
        self.assertNotEqual(result["best"]["revision"], doc.revision)
        with Image.open(result["best"]["image_path"]) as best:
            self.assertEqual(best.getpixel((0, 0)), (255, 0, 0))
        with self.assertRaises(WorkflowError):
            history.begin(doc)
        with self.assertRaises(WorkflowError):
            RunHistory(self.run, 2, "again")
        with self.assertRaises(WorkflowError):
            RunHistory(str(self.root / "excess"), 6, "too many")

    def prepare(self):
        schema = self.root / "schema.json"
        schema.write_text(json.dumps({"KSampler": {"output": ["LATENT"], "input": {
            "required": {"seed": ["INT"], "steps": ["INT", {"min": 1, "max": 100}]}}}}))
        path = self.root / "source.json"
        original = apply_workflow_patch(path, [dict(op="add_node", class_type="KSampler",
            node_id="1", inputs=dict(steps=20, seed=7))], create=True, object_info_path=schema)
        ctx = Mock()
        ctx.session.check_client_capability.return_value = True
        ctx.session.create_message = AsyncMock()
        return dict(ctx=ctx, workflow_path=str(path), goal="portrait", base_hash=original["revision"],
                    object_info_path=str(schema), output_dir=str(self.root), run_dir=self.run,
                    execute=True, use_vision=True)

    @staticmethod
    def reply(steps, preference=None):
        changes = [] if not steps else [dict(node_id="1", field="steps", value=steps, reason="details")]
        data = dict(verdict="adjust" if steps else "keep", findings=["portrait"],
                    preference=preference, changes=changes)
        return Mock(content=types.TextContent(type="text", text=json.dumps(data)))

    def job(self):
        return dict(state="success", outputs={"5": {"images": [
            dict(filename="result.png", type="output", subfolder="")]}})

    @patch("nodepilot.workflow.optimization.loop.get_job")
    @patch("nodepilot.workflow.optimization.loop.submit_workflow")
    def test_compare_and_stop(self, submit, job):
        args = self.prepare()
        session = args["ctx"].session
        session.create_message.side_effect = [self.reply(28), self.reply(32, "previous")]
        submit.side_effect = [dict(submitted=True, prompt_id=str(uuid4())) for _ in range(2)]
        job.return_value = self.job()
        result = asyncio.run(optimize_comfyui_workflow(**args))
        self.assertEqual(result["status"], "no_improvement")
        self.assertEqual(submit.call_count, 2)
        self.assertEqual(len(session.create_message.call_args.kwargs["messages"]), 3)
        self.assertEqual(result["best"]["index"], 1)
        second = WorkflowDocument.load(result["rounds"][1]["workflow_path"])
        self.assertEqual(second.data["1"]["inputs"], dict(seed=7, steps=28))
        self.assertEqual(WorkflowDocument.load(args["workflow_path"]).revision, args["base_hash"])

    @patch("nodepilot.workflow.optimization.loop.get_job")
    @patch("nodepilot.workflow.optimization.loop.submit_workflow")
    def test_limit_and_opt_in(self, submit, job):
        args = self.prepare()
        args["execute"] = False
        self.assertEqual(asyncio.run(optimize_comfyui_workflow(**args))["status"], "disabled")
        submit.assert_not_called()
        args.update(execute=True, max_rounds=1)
        submit.return_value = dict(submitted=True, prompt_id=str(uuid4()))
        job.return_value = self.job()
        args["ctx"].session.create_message.return_value = self.reply(30)
        result = asyncio.run(optimize_comfyui_workflow(**args))
        self.assertEqual(result["status"], "limit_reached")
        submit.assert_called_once()

    @patch("nodepilot.workflow.optimization.loop.get_job")
    @patch("nodepilot.workflow.optimization.loop.submit_workflow")
    def test_timeout_does_not_resubmit(self, submit, job):
        args = self.prepare()
        submit.return_value = dict(submitted=True, prompt_id="job")
        job.return_value = dict(state="unknown")
        with patch("nodepilot.workflow.optimization.loop.monotonic", side_effect=[1, 400]):
            result = asyncio.run(optimize_comfyui_workflow(**args))
        self.assertEqual(result["status"], "timeout")
        self.assertEqual(get_optimization_history(self.run)["rounds"][0]["prompt_id"], "job")
        submit.assert_called_once()
    @patch("nodepilot.workflow.optimization.loop.get_job")
    @patch("nodepilot.workflow.optimization.loop.submit_workflow")
    def test_repeated_parameters_stop_before_third_job(self, submit, job):
        args = self.prepare()
        submit.return_value = dict(submitted=True, prompt_id="job")
        job.return_value = self.job()
        args["ctx"].session.create_message.side_effect = [self.reply(28), self.reply(20, "current")]
        result = asyncio.run(optimize_comfyui_workflow(**args))
        self.assertEqual(result["status"], "repeated_workflow")
        self.assertEqual(result["best"]["index"], 2)
        self.assertEqual(submit.call_count, 2)

    @patch("nodepilot.workflow.optimization.loop.get_job")
    @patch("nodepilot.workflow.optimization.loop.submit_workflow")
    def test_reject_untrusted_output_path(self, submit, job):
        args = self.prepare()
        submit.return_value = dict(submitted=True, prompt_id="job")
        response = self.job()
        response["outputs"]["5"]["images"][0]["subfolder"] = "../"
        job.return_value = response
        result = asyncio.run(optimize_comfyui_workflow(**args))
        self.assertEqual(result["status"], "failed")
        args["ctx"].session.create_message.assert_not_awaited()
