"""ToolRouter interface. See docs/runtime.md for ownership and acceptance criteria."""

import re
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

    def recommend(self, goal: str, enabled: set[str], build_only: bool = False) -> dict:
        """Ordered suggestions only. Never execute a plan or grant permission."""
        text = goal.casefold()

        def has(*terms):
            return any(term in text for term in terms)

        negative = re.search(
            r"(?:不|别|无需|禁止|勿).{0,8}(?:跑图|出图|提交|执行|生图|生成图片|启动训练)|"
            r"(?:do not|don't|without|no|never)\s+(?:run|render|queue|submit|generat|train)", text
        )
        only = build_only or bool(negative) or has("只搭建", "只需要生成工作流", "仅搭建", "只生成工作流", "只要工作流",
                                 "不要跑", "不跑", "不执行", "不提交", "不出图", "不要出图", "不需要跑",
                                 "build only", "build-only", "do not run", "don't run", "no render")
        run = not only and has("并出图", "并生图", "直接出图", "直接生图", "跑图", "执行工作流", "提交工作流", "生成图片",
                               "render", "generate images", "run workflow", "submit")
        inv = "get_comfyui_inventory"
        read = "get_comfyui_workflow"
        patch = "apply_comfyui_workflow_patch"
        check = "validate_comfyui_workflow"
        plan = "plan_comfyui_workflow"
        compose = "compose_sdxl_workflow"
        steps = []
        hint = ""
        # Creation briefs can mention blur, validation, reference files and batch size.
        building = has("搭建", "新建工作流", "创建工作流", "设计工作流", "生成工作流",
                       "工作流设计", "build", "create a workflow", "design a workflow")
        if has("训练", "train lora", "lora training") and not building:
            task = "training"
            steps = ["list_lora_templates", "plan_lora_training"]
            if not only and has("开始训练", "启动训练", "start training"):
                steps.extend(["start_lora_training", "get_lora_job"])
        elif not building and has("诊断", "模糊", "拉丝", "报错", "故障", "修复错误",
                                  "diagnos", "blurry", "debug", "error"):
            task = "diagnose"
            steps = [read, check, "inspect_comfyui_images", "plan_comfyui_repair"]
            if not only and has("探测", "probe", "分段解码"):
                steps.append("probe_comfyui_workflow")
            hint = "按已有文件选择检查项。只有用户要求重跑诊断时才提交探测。"
        elif not building and (has("批量", "多轮", "batch", "轮次") or re.search(r"\d+\s*轮", text)):
            task = "batch"
            steps = ["get_comfyui_canvas"]
            if not only:
                steps.append("batch_generate_comfyui")
            hint = "画布批量任务先预览轮数和每轮张数。用户要求生成时才执行。"
        elif not building and has("画布", "canvas") and has("当前", "实时", "current", "live"):
            task = "canvas"
            steps = ["get_comfyui_canvas"]
            if has("编辑", "修改", "更新", "edit", "patch"):
                steps.append("patch_comfyui_canvas")
        elif not building and has("图片审查", "图片审核", "看图", "图片质量", "image review", "inspect image"):
            task = "review"
            steps = ["inspect_comfyui_images"]
            if has("视觉", "vision"):
                steps.append("review_comfyui_image")
        elif not building and has("查节点", "节点搜索", "搜索节点", "node schema", "search nodes"):
            task = "nodes"
            steps = ["search_comfyui_nodes", "get_comfyui_node_schema"]
        elif not building and has("修改", "编辑", "插入", "替换", "edit", "patch", "insert", "replace"):
            task = "edit"
            steps = [read, patch, check]
        elif has("校验", "验证工作流", "validate") and not building:
            task = "validate"
            steps = [check]
        elif has("查看模型", "有哪些模型", "查模型", "本机模型", "有哪些插件", "模型清单", "列出模型", "本地环境", "inventory", "list models") and not run and not building:
            task = "inventory"
            steps = [inv]
        elif has("任务状态", "任务进度", "job status", "prompt_id"):
            task = "status"
            steps = ["get_comfyui_job"]
        elif run and not building and has("已有", ".json", "existing"):
            task = "submit"
            steps = [check]
        else:
            custom = has("分支", "混合", "分区", "区域", "多角色", "后处理", "自由", "自主设计",
                         "branch", "blend", "regional", "custom", "postprocess")
            task = "custom_graph" if custom else "compose"
            steps = [inv]
            if has("lora"):
                steps.append("inspect_sdxl_compatibility")
            if custom:
                steps.extend(["search_comfyui_nodes", "get_comfyui_node_schema", plan, patch, check])
                hint = ("查相关节点后传 graph 自主设计。规划就绪后调用返回的工具并补 workflow_path。"
                        if plan in enabled else "按可用节点和端口自行设计。")
            else:
                if has("姿态", "比耶", "pose", "动作"):
                    steps.append("generate_comfyui_pose")
                steps.extend([compose if compose in enabled else plan, check])
                hint = "用本地预设填充未指定参数。"
        if task in ("custom_graph", "edit") and patch not in enabled:
            return dict(task=task, build_only=only, steps=[], hint="当前服务未启用工作流编辑。")
        if task == "compose" and compose not in enabled and plan not in enabled:
            return dict(task=task, build_only=only, steps=[], hint="当前服务未启用工作流搭建。")
        if run and task in ("edit", "custom_graph", "compose", "submit") and "submit_comfyui_workflow" in enabled:
            steps.extend(["submit_comfyui_workflow", "wait_comfyui_job"])
        available = [s for s in steps if s in enabled]
        if not available:
            hint = "当前服务未启用此任务所需工具。"
        return dict(task=task, build_only=only, steps=available, hint=hint)
