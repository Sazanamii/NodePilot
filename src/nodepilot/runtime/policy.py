"""Policy interface. See docs/runtime.md for ownership and acceptance criteria."""

from typing import Protocol

from .config import RuntimeSettings
from .contracts import Action, Decision, Mode, Task


class Policy(Protocol):
    def choose_mode(self, goal: str, requested: Mode | None = None) -> Mode: ...

    def evaluate(self, task: Task, action: Action) -> Decision: ...


class RuntimePolicy:
    def __init__(self, settings: RuntimeSettings, enabled: tuple[str, ...]):
        self.settings = settings
        self.enabled = frozenset(enabled)

    def choose_mode(self, goal: str, requested: Mode | None = None) -> Mode:
        if requested is not None:
            return requested
        text = goal.casefold()
        for mode, terms in (
            ("experiment", ("实验", "对照", "experiment", "ab测试")),
            ("fine", ("精修", "高质量", "精细", "诊断", "优化")),
            ("quick", ("cfg", "查版本", "仅校验", "改参数")),
        ):
            if any(term in text for term in terms):
                return mode
        return self.settings.default_mode

    def evaluate(self, task: Task, action: Action) -> Decision:
        if action.tool not in self.enabled:
            return Decision(status="deny", reason="disabled_tool")
        if action.tool == "start_lora_training" and action.origin != "requested":
            return Decision(status="deny", reason="training_requires_request")
        if task.build_only and (
            action.tool
            in {
                "submit_comfyui_workflow",
                "batch_generate_comfyui",
                "retry_failed_generations",
                "probe_comfyui_workflow",
                "experiment_comfyui_workflow",
                "start_lora_training",
                "optimize_comfyui_workflow",
            }
            or any(action.cost.get(k) for k in ("probe_runs", "extra_images", "variants"))
        ):
            return Decision(status="deny", reason="build_only")
        if action.origin == "automatic" and action.tool in {
            "submit_comfyui_workflow",
            "batch_generate_comfyui",
            "retry_failed_generations",
            "experiment_comfyui_workflow",
            "probe_comfyui_workflow",
            "optimize_comfyui_workflow",
        }:
            return Decision(status="pending", reason="gpu_limits_required")
        limits = self.settings.modes[task.mode]
        for key, amount in action.cost.items():
            if amount > getattr(limits, "max_" + key):
                return Decision(status="deny", reason="over_limit:" + key)
        return Decision(status="allow", reason="within_limits")
