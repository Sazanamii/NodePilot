"""ToolRouter interface. See docs/runtime.md for ownership and acceptance criteria."""

from typing import Protocol

from .contracts import Task


class ToolRouter(Protocol):
    def candidates(self, task: Task, goal: str, enabled: tuple[str, ...]) -> tuple[str, ...]: ...


class GoalRouter:
    """Advisory discovery only. Never changes authorization or registration."""

    core = (
        "get_comfyui_inventory",
        "get_comfyui_workflow",
        "plan_comfyui_workflow",
        "apply_comfyui_workflow_patch",
        "validate_comfyui_workflow",
        "get_comfyui_job",
    )
    groups = (
        (("姿态", "动作", "pose", "controlnet"), ("pose", "controlnet")),
        (("实验", "对照", "experiment", "ab测试"), ("experiment", "variant", "compare")),
        (("训练", "train"), ("training", "lora_job", "lora_templates")),
        (("诊断", "错误", "修复", "diagnos", "probe"), ("diagnos", "repair", "probe", "inspect")),
        (("批量", "轮", "batch"), ("batch", "retry_failed")),
        (("生成", "出图", "生图", "submit"), ("submit", "wait_", "compose_")),
        (("节点", "node"), ("node_schema", "search_", "connect_")),
        (("画布", "canvas"), ("canvas",)),
        (("审核", "review"), ("review", "inspect_comfyui_images")),
        (("lora",), ("insert_comfyui_lora",)),
    )

    def candidates(self, task: Task, goal: str, enabled: tuple[str, ...]) -> tuple[str, ...]:
        text = goal.casefold()
        tags = [
            tag for terms, group in self.groups if any(t in text for t in terms) for tag in group
        ]
        return tuple(
            dict.fromkeys(
                name for name in enabled if name in self.core or any(tag in name for tag in tags)
            )
        )
