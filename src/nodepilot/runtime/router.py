"""ToolRouter interface. See docs/runtime.md and docs/P0-意图识别与工具上下文开发规范.md."""

from __future__ import annotations

import re
from typing import Protocol

from .contracts import Task
from .intent import Analysis, analyze

READ = "get_comfyui_workflow"
PATCH = "apply_comfyui_workflow_patch"
CHECK = "validate_comfyui_workflow"
PLAN = "plan_comfyui_workflow"
COMPOSE = "compose_sdxl_workflow"
INVENTORY = "get_comfyui_inventory"
INSERT_LORA = "insert_comfyui_lora"
INSERT_CONTROL = "insert_comfyui_controlnet"
EXPERIMENT = "experiment_comfyui_workflow"
INSPECT = "inspect_comfyui_images"
REVIEW = "review_comfyui_image"
PROBE = "probe_comfyui_workflow"
SUBMIT = "submit_comfyui_workflow"
WAIT = "wait_comfyui_job"
START_TRAIN = "start_lora_training"
GET_JOB = "get_lora_job"
BATCH = "batch_generate_comfyui"
CANVAS = "get_comfyui_canvas"
PATCH_CANVAS = "patch_comfyui_canvas"

BLOCKED_BUILD = {
    SUBMIT,
    WAIT,
    BATCH,
    "retry_failed_generations",
    PROBE,
    EXPERIMENT,
    "optimize_comfyui_workflow",
    START_TRAIN,
    GET_JOB,
    "plan_comfyui_diagnostic_repair",
    REVIEW,
}
WRITE_DEFAULT = {
    PATCH,
    COMPOSE,
    "compose_comfyui_region_repair",
    "duplicate_workflow",
    "generate_comfyui_pose",
    INSERT_LORA,
    INSERT_CONTROL,
    "insert_comfyui_subgraph",
    "lock_comfyui_dependencies",
    "remember_comfyui_experiment",
}
BUILDING = (
    "搭建", "新建工作流", "创建工作流", "创建新工作流", "设计工作流", "生成工作流",
    "工作流设计", "做一个工作流", "做工作流", "建一个工作流", "新建一个工作流",
    "生成一个工作流", "规划工作流", "构建工作流", "build", "create a workflow",
    "create workflow", "design a workflow", "compose a workflow", "new workflow",
    "make a workflow", "workflow design",
)
CUSTOM = (
    "分支", "混合", "分区", "区域", "多角色", "后处理", "自由", "自主设计", "自定义",
    "branch", "blend", "regional", "multi-character", "multi character", "custom",
    "postprocess", "post-processing", "region control", "region",
)
TRAINING = ("训练", "lora training", "train lora", "train a lora", "train the lora",
            "fine-tune", "fine tune", "finetune")
EXPERIMENT_TERMS = ("实验", "对照实验", "参数实验", "固定种子", "ab测试", "ab 测试",
                    "experiment", "a/b test", "parameter sweep")
DIAGNOSE = (
    "诊断", "排查", "报错", "错误", "故障", "修复错误", "失败原因", "发丝", "模糊",
    "拉丝", "伪影", "噪点", "diagnos", "debug", "error", "blur", "blurry", "artifact",
    "failed", "why is",
)
REVIEW_TERMS = ("图片审查", "图片审核", "图片质量", "检查图片", "看图", "image review",
                "inspect image", "image quality", "check image")
NODE_TERMS = ("查节点", "节点搜索", "搜索节点", "节点定义", "节点schema", "node schema",
              "search nodes", "find node", "node definition")
EDIT_TERMS = (
    "修改", "编辑", "改成", "改为", "改一下", "改", "调整", "调到", "调成", "调低",
    "调高", "设置", "设为", "降噪", "插入", "替换", "删除", "移除", "更新", "加一个",
    "edit", "modify", "update", "change", "adjust", "denoise", "insert", "replace",
    "remove", "delete", "patch",
)
OP_DETAIL = (
    "降噪", "denoise", "cfg", "步数", "steps", "采样", "sampler", "种子", "seed",
    "参数", "节点", "node", "模型", "model", "lora", "提示词", "prompt", "尺寸",
    "分辨率", "宽度", "高度", "批量", "batch", "文本", "text", "数值", "设为", "调到",
    "改成", "替换", "插入", "删除", "移除", "0.", "5",
)
VALIDATE_TERMS = ("校验", "验证工作流", "检查工作流", "validate", "check workflow")
INVENTORY_TERMS = (
    "查看模型", "有哪些模型", "查模型", "本机模型", "有哪些插件", "模型清单",
    "列出模型", "本地环境", "模型和插件", "插件列表", "inventory", "list models",
    "which models", "installed models",
)
STATUS_TERMS = ("任务状态", "任务进度", "任务结果", "查询任务", "job status",
                "prompt_id", "job progress", "check job", "批量状态", "批次状态",
                "batch status", "batch_id")
VISION_TERMS = ("视觉", "视觉审核", "视觉审查", "vision", "upload review")
PROBE_TERMS = ("探测", "probe", "分段解码", "stage diagnose")
LUNA_INSERT = ("插入", "添加", "加上", "加", "insert", "add")
BATCH_RE = re.compile(
    r"(?:\d+\s*(?:轮|张)|每轮|多轮|轮次|批量|batch(?!\s*size)|rounds?|"
    r"images?\s+per\s+round)",
    re.IGNORECASE,
)
BUILDING_RE = re.compile(
    r"(?:新建|创建|搭建|设计|生成|构建|做|建|搞)[^，。,.!?]{0,24}工作流",
    re.IGNORECASE,
)


def _is_image_path(path: str) -> bool:
    return path.casefold().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp"))


class ToolRouter(Protocol):
    def candidates(self, task: Task, goal: str, enabled: tuple[str, ...]) -> tuple[str, ...]: ...


class GoalRouter:
    """Advisory discovery only. Never changes authorization or registration."""

    core = (INVENTORY, READ, PLAN, PATCH, CHECK, "get_comfyui_job")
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
        route = self.recommend(goal, set(enabled), task.build_only)
        planned = set(route["steps"])
        tags = [
            tag for terms, group in self.groups if any(t in text for t in terms) for tag in group
        ]
        return tuple(
            dict.fromkeys(
                name
                for name in enabled
                if name in self.core
                or name in planned
                or any(tag in name for tag in tags)
            )
        )

    def recommend(self, goal: str, enabled: set[str] | tuple[str, ...], build_only: bool = False) -> dict:
        """Ordered suggestions only. Never execute a plan or grant permission."""
        available = set(enabled)
        intent = analyze(goal, build_only)
        text = intent.text
        target = "unknown"
        question = None
        hint = ""
        reason = "matched"
        status = "ready"
        plan: list[tuple[str, bool]] = []
        task = "unknown"

        def has(*terms: str) -> bool:
            return intent.has(*terms)

        def finish(task_name, target_name, plan_items, *, ready_hint="", status_value="ready",
                   reason_value="matched", question_value=None, constraints=None):
            return self._finish(
                intent,
                available,
                task_name,
                target_name,
                plan_items,
                ready_hint=ready_hint,
                status=status_value,
                reason=reason_value,
                question=question_value,
                constraints=constraints,
            )

        def blocked(task_name, target_name, status_value, reason_value, hint_value="",
                    question_value=None):
            return self._result(
                intent,
                task_name,
                target_name,
                [],
                status=status_value,
                reason=reason_value,
                hint=hint_value,
                question=question_value,
            )

        # Target conflict: a source file and the live canvas both mentioned.
        check_run = bool(intent.files and re.search(r"能不能运行|能否运行|是否可运行|能运行吗", goal))
        if intent.uncertain and not check_run and not has(*VALIDATE_TERMS):
            return blocked("unknown", "file" if intent.files else "unknown", "needs_input",
                           "ambiguous_execution", "尚未确认执行范围。",
                           "只检查可行性，还是需要实际执行？")
        if intent.source_files and intent.canvas:
            return blocked(
                "edit" if has(*EDIT_TERMS) else "canvas",
                "unknown",
                "needs_input",
                "ambiguous_target",
                "请明确要操作的是工作流文件还是当前画布标签页。",
                "请明确要操作的是工作流文件还是当前画布标签页。",
            )
        if len(intent.source_files) > 1 and not BATCH_RE.search(text):
            return blocked(
                "edit" if has(*EDIT_TERMS) else "unknown",
                "unknown",
                "needs_input",
                "ambiguous_target",
                "检测到多个源文件，请指定一个目标文件。",
                "检测到多个源文件，请指定一个目标文件。",
            )

        building = has(*BUILDING) or bool(BUILDING_RE.search(text))
        custom = has(*CUSTOM) if building else False
        create = intent.only_build and has("工作流", "workflow") and not has(*EDIT_TERMS)
        if building or create:
            task = "custom_graph" if custom else "compose"
            target = "new"
            plan = [(INVENTORY, False)]
            if has("lora"):
                plan.append(("inspect_sdxl_compatibility", False))
            if custom:
                plan.extend(
                    [
                        ("search_comfyui_nodes", False),
                        ("get_comfyui_node_schema", False),
                        (PLAN, False),
                        (PATCH, False),
                        (CHECK, False),
                    ]
                )
                hint = (
                    "先查询所需节点，再用 plan_comfyui_workflow(graph=...) 自主设计，"
                    "随后补丁并校验。"
                )
            else:
                if has("姿态", "比耶", "pose", "动作", "姿势"):
                    plan.append(("generate_comfyui_pose", False))
                builder = PLAN if intent.preview and PLAN in available else (
                    COMPOSE if COMPOSE in available else PLAN
                )
                if intent.preview:
                    plan = [(INVENTORY, False), (builder, True)]
                else:
                    plan.extend([(builder, True), (CHECK, False)])
                hint = "用本地预设填充未指定参数。避免模糊等描述属于新建要求，不触发诊断。"
            if intent.output_files:
                hint += f" 输出到 {intent.output_files[0]}，不要覆盖已有文件。"
            plan = self._append_execution(intent, plan, available)
            return self._finish(
                intent,
                available,
                task,
                target,
                plan,
                ready_hint=hint,
                reason="matched",
                requires_any=(PLAN, PATCH) if custom else None,
            )

        training_terms = has(*TRAINING) or (has("lora") and has("train", "training"))
        if training_terms:
            task = "training"
            target = "training"
            plan = [("list_lora_templates", False), ("plan_lora_training", True)]
            if intent.start_training:
                plan.extend([(START_TRAIN, True), (GET_JOB, False)])
            hint = "仅在用户明确要求启动训练时才调用 start_lora_training；先提供本地模板与计划。"
            return finish(
                task,
                target,
                plan,
                ready_hint=hint,
                reason_value="matched",
            )

        if has(*STATUS_TERMS):
            task = "status"
            target = "job"
            if has("批量状态", "批次状态", "batch_id", "batch status"):
                plan = [("get_comfyui_batch_status", True)]
            else:
                plan = [("get_comfyui_job", True)]
            return finish(
                task,
                target,
                plan,
                ready_hint="按业务标识查询原任务，不重新提交。",
                reason_value="matched",
            )

        if not has(*EXPERIMENT_TERMS) and BATCH_RE.search(text):
            task = "batch"
            if intent.source_files:
                return blocked(
                    "batch",
                    "file",
                    "unsupported",
                    "file_batch_unavailable",
                    "当前批量能力依赖可见的画布标签页，不能直接对工作流文件循环提交或操作默认标签页。",
                )
            if not intent.canvas:
                return blocked(
                    "batch",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "请说明要批量操作的当前画布标签页，或先读取可见画布。",
                    "请说明要批量操作的当前画布标签页，或先读取可见画布。",
                )
            plan = [(CANVAS, True), (BATCH, True)]
            hint = "先读取画布并核对标签页、版本、每轮张数与轮数；确认后再以明确执行请求调用 batch_generate_comfyui。"
            if intent.preview:
                hint += " 仅预览时保持 execute=false，不排队。"
            return finish("batch", "canvas", plan, ready_hint=hint, reason_value="matched")

        experiment_terms = has(*EXPERIMENT_TERMS)
        if experiment_terms:
            task = "experiment"
            if not intent.source_files:
                return blocked(
                    "experiment",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "请提供要做参数实验的工作流文件路径。",
                    "请提供要做参数实验的工作流文件路径。",
                )
            target = "file"
            plan = [(READ, False), (EXPERIMENT, True)]
            preview = intent.preview or not intent.run
            hint = "实验先预览组合与差异；审核版本后再决定是否执行。"
            if preview:
                hint += " 调用 experiment_comfyui_workflow 时保持 execute=false。"
                reason = "experiment_preview"
            return finish(
                task,
                target,
                plan,
                ready_hint=hint,
                reason_value=reason,
            )

        diagnose_terms = has(*DIAGNOSE)
        image_only = intent.image or any(_is_image_path(p) for p in intent.source_files)
        if diagnose_terms and not intent.only_build:
            task = "diagnose"
            if image_only and (
                intent.preview
                or has("只看", "已有图片", "现有图片", "已有成图", "成图", "不重跑")
                or any(_is_image_path(p) for p in intent.source_files)
            ):
                target = "image"
                plan = [(INSPECT, True)]
                if has(*VISION_TERMS) and not intent.preview:
                    plan.append((REVIEW, False))
                hint = "只检查已有图片；未提供路径时请补充图片路径。不要重新提交探测。"
            else:
                target = "file" if intent.source_files else "canvas" if intent.canvas else "unknown"
                plan = [
                    (READ, False),
                    (CHECK, False),
                    (INSPECT, False),
                    ("plan_comfyui_repair", False),
                ]
                if has(*PROBE_TERMS) and not intent.preview:
                    plan.append((PROBE, False))
                if has(*VISION_TERMS) and not intent.preview:
                    plan.append((REVIEW, False))
                hint = "按已有文件选择检查项。只有用户要求重跑诊断时才提交探测。"
            return finish(task, target, plan, ready_hint=hint, reason_value="matched")

        if has(*REVIEW_TERMS) or (image_only and has("审查", "审核", "检查", "inspect", "review")):
            task = "review"
            target = "image"
            plan = [(INSPECT, True)]
            if has(*VISION_TERMS):
                plan.append((REVIEW, True))
            elif has("审核", "审查", "review"):
                hint = "默认仅本地检查；需要视觉审核时明确指定 use_vision 与视觉请求。"
            return finish(task, target, plan, ready_hint=hint, reason_value="matched")

        if has(*NODE_TERMS):
            task = "nodes"
            target = "file" if intent.source_files else "unknown"
            return finish(
                task,
                target,
                [("search_comfyui_nodes", False), ("get_comfyui_node_schema", False)],
                ready_hint="先搜索节点类，再按 class_type 获取完整定义。",
                reason_value="matched",
            )

        edit_terms = has(*EDIT_TERMS)
        if edit_terms:
            task = "edit"
            if len(intent.source_files) > 1:
                return blocked(
                    "edit",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "检测到多个源文件，请指定一个要修改的工作流。",
                    "检测到多个源文件，请指定一个要修改的工作流。",
                )
            if intent.source_files:
                target = "file"
            elif intent.canvas:
                target = "canvas"
                plan = [(CANVAS, True), (PATCH_CANVAS, True)]
                hint = "先读取当前画布，再用返回的版本预览补丁；仅预览时保持 apply=false。"
                return finish(
                    "canvas",
                    "canvas",
                    plan,
                    ready_hint=hint,
                    reason_value="edit_existing",
                )
            else:
                detail = has(*OP_DETAIL)
                if not detail:
                    return blocked(
                        "edit",
                        "unknown",
                        "needs_input",
                        "unrecognized_goal",
                        "请说明要操作的工作流文件或画布，以及具体要修改的内容。",
                        "请说明要操作的工作流文件或画布，以及具体要修改的内容。",
                    )
                return blocked(
                    "edit",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "请提供要修改的工作流文件路径，或说明操作当前画布。",
                    "请提供要修改的工作流文件路径，或说明操作当前画布。",
                )
            if has(*LUNA_INSERT) and has("lora"):
                plan = [
                    (READ, True),
                    ("inspect_sdxl_compatibility", False),
                    (INSERT_LORA, True),
                    (CHECK, False),
                ]
                hint = "先读取目标文件与 LoRA 兼容信息，再插入并校验；不推荐训练入口。"
                hint += " 无法唯一确定目标节点时停止写入并请用户选择。"
            elif has(*LUNA_INSERT) and has("controlnet", "控制网"):
                plan = [(READ, True), (INSERT_CONTROL, True), (CHECK, False)]
                hint = "先读取目标文件与节点，再插入 ControlNet 并校验。"
            else:
                plan = [(READ, True), (PATCH, True), (CHECK, False)]
                hint = "先读取工作流确认节点与连线，再修改并校验。"
                if has("第二次采样", "采样降噪", "采样器"):
                    hint += " 需按实际图连接确定目标采样器，不能凭节点编号或猜测写入。"
                if intent.output_files:
                    hint += f" 源文件 {intent.source_files[0]}，另存到 {intent.output_files[0]}，不要覆盖源文件。"
            plan = self._append_execution(intent, plan, available)
            return finish(
                task,
                target,
                plan,
                ready_hint=hint,
                reason_value="edit_existing",
            )

        if has(*VALIDATE_TERMS) or check_run:
            task = "validate"
            if intent.source_files:
                target = "file"
            elif intent.canvas:
                target = "canvas"
            else:
                return blocked(
                    "validate",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "请提供要校验的工作流文件路径。",
                    "请提供要校验的工作流文件路径。",
                )
            plan = [(CHECK, True)]
            if intent.run and target == "file" and not intent.preview and not intent.only_build:
                task = "submit"
                plan.extend([(SUBMIT, True), (WAIT, False)])
                hint = "先校验再提交；提交后按 prompt_id 查询历史确认结果。"
            else:
                hint = "校验只检查本地工作流与声明性提交阻塞，不运行 GPU 任务。"
            return finish(
                task,
                target,
                plan,
                ready_hint=hint,
                reason_value="matched",
            )

        if has(*INVENTORY_TERMS):
            task = "inventory"
            target = "inventory"
            return finish(
                task,
                target,
                [(INVENTORY, True)],
                ready_hint="入口会直接完成本地库存查询并过滤关键词。",
                reason_value="matched",
            )

        if has(*STATUS_TERMS):
            task = "status"
            target = "job"
            if has("批量状态", "批次状态", "batch_id", "batch status"):
                plan = [("get_comfyui_batch_status", True)]
            else:
                plan = [("get_comfyui_job", True)]
            return finish(
                task,
                target,
                plan,
                ready_hint="按业务标识查询原任务，不重新提交。",
                reason_value="matched",
            )

        if intent.canvas and not intent.source_files:
            task = "canvas"
            target = "canvas"
            plan = [(CANVAS, True)]
            if has("编辑", "修改", "更新", "patch", "改"):
                plan.append((PATCH_CANVAS, True))
                reason = "edit_existing"
            else:
                reason = "matched"
            return finish(
                task,
                target,
                plan,
                ready_hint="读取可见本地标签页；写入前按返回版本预览并确认。",
                reason_value=reason,
            )

        if intent.run and (intent.source_files or intent.output_files):
            task = "submit"
            if not intent.source_files:
                return blocked(
                    "submit",
                    "unknown",
                    "needs_input",
                    "ambiguous_target",
                    "请提供要提交的工作流文件路径。",
                    "请提供要提交的工作流文件路径。",
                )
            plan = [(CHECK, True), (SUBMIT, True), (WAIT, False)]
            return finish(
                task,
                "file",
                plan,
                ready_hint="先校验再提交；提交后按 prompt_id 查询历史确认结果，超时不自动重发。",
                reason_value="matched",
            )

        return blocked(
            "unknown",
            "unknown",
            "needs_input",
            "unrecognized_goal",
            "未识别到明确的工作流目标，请说明要操作的文件或当前画布以及具体动作。",
            "未识别到明确的工作流目标，请说明要操作的文件或当前画布以及具体动作。",
        )

    def _append_execution(self, intent: Analysis, plan: list[tuple[str, bool]], available: set[str]):
        if not intent.run or intent.only_build or intent.preview:
            return plan
        plan = [(tool, required or tool == CHECK) for tool, required in plan]
        plan.extend([(SUBMIT, True), (WAIT, False)])
        return plan

    def _finish(
        self,
        intent: Analysis,
        available: set[str],
        task: str,
        target: str,
        plan: list[tuple[str, bool]],
        *,
        ready_hint: str = "",
        status: str = "ready",
        reason: str = "matched",
        question: str | None = None,
        constraints=None,
        requires_any: tuple[str, ...] | None = None,
    ):
        if status != "ready":
            return self._result(
                intent, task, target, [], status=status, reason=reason, hint=ready_hint,
                question=question, constraints=constraints,
            )
        filtered: list[tuple[str, bool]] = []
        removed_required: list[str] = []
        for tool, required in plan:
            if intent.only_build and tool in BLOCKED_BUILD:
                if required:
                    removed_required.append(tool)
                continue
            if intent.preview and tool in WRITE_DEFAULT:
                if required:
                    removed_required.append(tool)
                continue
            if intent.no_training and tool in (START_TRAIN, GET_JOB):
                if required and task == "training":
                    removed_required.append(tool)
                continue
            if tool in available:
                filtered.append((tool, required))
            elif required:
                removed_required.append(tool)
        steps = [tool for tool, _ in filtered]
        if removed_required:
            missing = ", ".join(dict.fromkeys(removed_required))
            return self._result(
                intent,
                task,
                target,
                [],
                status="unsupported",
                reason="required_tool_disabled",
                hint=f"当前服务未启用必要工具：{missing}，已停止推荐。",
                constraints=constraints,
            )
        if not steps or (requires_any and not any(tool in steps for tool in requires_any)):
            return self._result(
                intent,
                task,
                target,
                [],
                status="unsupported",
                reason="required_tool_disabled",
                hint="当前服务未启用此任务所需工具，已停止推荐。",
                constraints=constraints,
            )
        return self._result(
            intent,
            task,
            target,
            steps,
            status="ready",
            reason=reason,
            hint=ready_hint,
            question=question,
            constraints=constraints,
        )

    def _result(
        self,
        intent: Analysis,
        task: str,
        target: str,
        steps: list[str],
        *,
        status: str,
        reason: str,
        hint: str = "",
        question: str | None = None,
        constraints=None,
    ) -> dict:
        result = dict(
            task=task,
            build_only=intent.build_only,
            target=target,
            route_status=status,
            reason_code=reason,
            constraints=list(intent.constraints if constraints is None else constraints),
            completed=[],
            steps=steps if status == "ready" else [],
            next_tool=steps[0] if status == "ready" and steps else None,
            hint=hint,
        )
        if status == "needs_input" and question:
            result["question"] = question
        return result
