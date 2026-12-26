import argparse
import json
from pathlib import Path
from typing import Any

from ..errors import WorkflowError, run_with_errors
from ..connections import auto_connect_workflow
from .storage import _read_json
from .document import get_workflow_summary
from .validation import validate_workflow
from .patch import apply_workflow_patch


def _add_schema_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--object-info", help="本地 object_info JSON 路径")
    parser.add_argument(
        "--refresh-schema",
        action="store_true",
        help="忽略缓存，从运行中的 ComfyUI 刷新节点定义",
    )
    parser.add_argument("--json", action="store_true", help="输出单行紧凑 JSON")


def _print_view(view: dict[str, Any], compact: bool) -> None:
    print(
        json.dumps(
            view,
            ensure_ascii=False,
            separators=(",", ":") if compact else None,
            indent=None if compact else 2,
        )
    )


def _run_summary(args: argparse.Namespace) -> int:
    view = get_workflow_summary(args.workflow, args.node_id)
    _print_view(view, args.json)
    return 0


def _run_validate(args: argparse.Namespace) -> int:
    view = validate_workflow(args.workflow, args.object_info, args.refresh_schema)
    _print_view(view, args.json)
    return 0 if view["valid"] else 1


def _parse_assignment(assignment: str) -> tuple[str, str, Any]:
    target, separator, raw_value = assignment.partition("=")
    if not separator:
        raise WorkflowError(f"参数赋值缺少 '=': {assignment}")
    node_id, field_separator, field = target.rpartition(".")
    if not node_id or not field_separator or not field:
        raise WorkflowError(f"参数目标应为 NODE.PARAM: {target}")
    try:
        value = json.loads(raw_value)
    except json.JSONDecodeError:
        value = raw_value
    return node_id, field, value


def _run_patch(args: argparse.Namespace) -> int:
    grouped: dict[str, dict[str, Any]] = {}
    for assignment in args.assignments:
        node_id, field, value = _parse_assignment(assignment)
        grouped.setdefault(node_id, {})[field] = value
    operations = [
        {"op": "set_parameters", "node_id": node_id, "values": values}
        for node_id, values in grouped.items()
    ]
    if args.operations:
        extra = _read_json(Path(args.operations))
        if not isinstance(extra, list):
            raise WorkflowError("operations 必须为数组")
        operations.extend(extra)
    if args.seed is not None:
        operations.append(dict(op="set_seeds", seed=args.seed, scope=args.seed_scope))
    view = apply_workflow_patch(
        draft=args.draft,
        create=args.create,
        workflow_path=args.workflow,
        operations=operations,
        out_path=args.out,
        base_hash=args.base_hash,
        overwrite=args.overwrite,
        object_info_path=args.object_info,
        refresh_schema=args.refresh_schema,
    )
    _print_view(view, args.json)
    return 0 if view["success"] else 1


def _run_connect(args: argparse.Namespace) -> int:
    result = auto_connect_workflow(
        args.workflow, apply=args.apply, base_hash=args.base_hash, out_path=args.out,
        object_info_path=args.object_info, refresh_schema=args.refresh_schema,
    )
    _print_view(result, args.json)
    return int(bool(result["errors"]))


def _run_repair(args: argparse.Namespace) -> int:
    from ...supervisor.repair import repair_workflow

    result = repair_workflow(
        args.workflow, apply=args.apply, seed=args.seed, base_hash=args.base_hash,
        out_path=args.out, object_info_path=args.object_info, refresh_schema=args.refresh_schema,
    )
    _print_view(result, args.json)
    return int(bool(result["errors"]))


def register(subparsers: Any) -> None:
    repair = subparsers.add_parser("workflow-repair", help="Check connections and pending seeds")
    repair.add_argument("--workflow", required=True)
    repair.add_argument("--apply", action="store_true")
    repair.add_argument("--seed", type=lambda value: value if value == "random" else int(value), default="random")
    repair.add_argument("--out")
    repair.add_argument("--base-hash")
    _add_schema_arguments(repair)
    repair.set_defaults(handler=lambda args: run_with_errors(_run_repair, args))


    connect = subparsers.add_parser("workflow-connect", help="预览或补齐唯一匹配的必填端口")
    connect.add_argument("--workflow", required=True)
    connect.add_argument("--apply", action="store_true", help="将确定的连接另存为新草稿")
    connect.add_argument("--out", help="另存路径，仅在 --apply 时使用")
    connect.add_argument("--base-hash", help="检查预览时的版本号")
    _add_schema_arguments(connect)
    connect.set_defaults(handler=lambda args: run_with_errors(_run_connect, args))

    summary = subparsers.add_parser(
        "workflow-summary", help="读取 UI 工作流的精简节点摘要"
    )
    summary.add_argument("--workflow", required=True, help="UI 工作流 JSON 路径")
    summary.add_argument("--node-id", help="只查看一个节点的参数与连接")
    summary.add_argument("--json", action="store_true", help="输出单行紧凑 JSON")
    summary.set_defaults(handler=lambda args: run_with_errors(_run_summary, args))

    validate = subparsers.add_parser(
        "workflow-validate", help="根据节点 Schema 校验 UI 工作流参数"
    )
    validate.add_argument("--workflow", required=True, help="UI 工作流 JSON 路径")
    _add_schema_arguments(validate)
    validate.set_defaults(handler=lambda args: run_with_errors(_run_validate, args))

    patch = subparsers.add_parser(
        "workflow-patch", help="批量修改 UI 工作流参数并另存文件"
    )
    patch.add_argument("--workflow", required=True, help="UI 工作流 JSON 路径")
    patch.add_argument(
        "--set",
        dest="assignments",
        action="append",
        default=[],
        metavar="NODE.PARAM=VALUE",
        help="参数赋值，值优先按 JSON 解析；可重复使用",
    )
    patch.add_argument("--operations", help="Patch JSON 数组文件，在 --set 之后应用")
    patch.add_argument("--draft", action="store_true", help="允许缺少连线或待填写种子")
    patch.add_argument("--seed", type=lambda s: s if s == "random" else int(s))
    patch.add_argument("--seed-scope", choices=("pending", "all"), default="pending")
    patch.add_argument("--create", action="store_true")
    patch.add_argument("--out", help="输出路径，默认为 <原名>.edited.json")
    patch.add_argument("--base-hash", help="仅当原工作流 revision 匹配时修改")
    patch.add_argument("--overwrite", action="store_true", help="允许覆盖已有文件")
    _add_schema_arguments(patch)
    patch.set_defaults(handler=lambda args: run_with_errors(_run_patch, args))
