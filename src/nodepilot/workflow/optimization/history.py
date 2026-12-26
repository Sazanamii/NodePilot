"""One write-once directory per optimization run, with an atomic progress report."""

from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from ..image_quality.analysis import inspect_image, load_image
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.storage import _read_json, _write_json_atomic


def get_optimization_history(run_dir: str) -> dict[str, Any]:
    """Read the last persisted status, all round records and the best image/workflow pair."""
    report = _read_json(Path(run_dir).expanduser() / "history.json")
    if not isinstance(report, dict) or report.get("format") != "nodepilot-optimization-v1":
        raise WorkflowError("不是有效的优化历史")
    return report


class RunHistory:
    def __init__(self, run_dir: str, limit: int, goal: str):
        if type(limit) is not int or not 1 <= limit <= 5:
            raise WorkflowError("每次运行允许 1 至 5 轮，包含首次出图")
        self.root = Path(run_dir).expanduser().resolve()
        try:
            self.root.mkdir(parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise WorkflowError("请为新任务指定尚不存在的目录") from exc
        self.report = dict(format="nodepilot-optimization-v1", goal=goal, limit=limit,
                           run_dir=str(self.root), rounds=[], best=None)
        self.save("created")

    def save(self, status, **details):
        self.report.update(status=status, **details)
        _write_json_atomic(self.root / "history.json", self.report)
        return self.report

    def begin(self, doc: WorkflowDocument):
        rounds = self.report["rounds"]
        if len(rounds) >= self.report["limit"]:
            raise WorkflowError("已达到迭代上限")
        index = len(rounds) + 1
        path = self.root / f"round-{index}.json"
        _write_json_atomic(path, doc.canvas, overwrite=False)
        record = dict(index=index, revision=doc.revision, workflow_path=str(path), images=[])
        rounds.append(record)
        self.save("prepared")
        return record

    def capture(self, paths):
        record = self.report["rounds"][-1]
        if not 1 <= len(paths) <= 16 or record["images"]:
            raise WorkflowError("每轮仅归档一次，需提供 1 至 16 张图片")
        for i, source in enumerate(paths, 1):
            image = load_image(str(source))
            path = self.root / f"round-{record['index']}-{i}.png"
            with path.open("xb") as file:
                image.info.clear()
                image.save(file, format="PNG")
            assessment = inspect_image(image)
            item = dict(image_path=str(path), **assessment)
            record["images"].append(item)
        # This only selects which candidate to review. Equal warning counts retain order.
        candidate = min(record["images"], key=lambda item: len(item["warnings"]))
        record["candidate"] = candidate["image_path"]
        self.save("captured")
        return candidate["image_path"]

    def compare(self, preference: str):
        record = self.report["rounds"][-1]
        previous = self.report["best"]
        if preference not in {"current", "previous", "tie"} or (not previous and preference != "current"):
            raise WorkflowError("无效的候选图比较结果")
        record["preference"] = preference
        if preference == "current":
            self.report["best"] = dict(index=record["index"], revision=record["revision"],
                                       workflow_path=record["workflow_path"], image_path=record["candidate"])
        self.save("compared")
