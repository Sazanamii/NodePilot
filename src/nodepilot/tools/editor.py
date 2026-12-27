from typing import Any

from mcp.server.fastmcp import FastMCP

from ..workflow.canvas_bridge.history import list_comfyui_canvas_backups, restore_comfyui_canvas
from ..workflow.canvas_bridge.client import patch_comfyui_canvas
from ..workflow.canvas_bridge import get_comfyui_canvas
from ..workflow.composition.region import compose_comfyui_region_repair
from ..workflow.composition.insert import insert_comfyui_controlnet, insert_comfyui_lora
from ..workflow.workflow_editor.duplicate import duplicate_workflow
from .pose import generate_comfyui_pose
from ..workflow.composition import compose_sdxl_workflow
from ..workflow.connections import auto_connect_workflow

from ..workflow.workflow_editor import (
    NodeRegistry,
    Operation,
    apply_workflow_patch,
    get_workflow_summary,
    validate_workflow,
)


def search_comfyui_nodes(
    query: str,
    limit: int = 10,
    refresh: bool = False,
    object_info_path: str | None = None,
) -> dict[str, Any]:
    """Search installed ComfyUI node classes by purpose, name, or category.
    Return at most limit concise matches. Use this before requesting a schema;
    do not fetch the complete object_info catalog into the conversation.
    """
    registry = NodeRegistry.load(object_info_path, refresh)
    return registry.search(query, limit)


def get_comfyui_node_schema(
    class_type: str,
    refresh: bool = False,
    object_info_path: str | None = None,
) -> dict[str, Any]:
    """Get the exact input, parameter, and output schema for one ComfyUI node
    class returned by search_comfyui_nodes. Use this before setting parameters.
    """
    return NodeRegistry.load(object_info_path, refresh).get(class_type)


def get_comfyui_workflow(
    workflow_path: str,
    node_id: str | None = None,
) -> dict[str, Any]:
    """Read a UI 0.4 ComfyUI workflow file. Without node_id, return only a
    compact node list and revision. With node_id, also return that node's current
    parameters and connections. Includes positions and pending seeds.
    """
    return get_workflow_summary(workflow_path, node_id)


def validate_comfyui_workflow(
    workflow_path: str,
    refresh_schema: bool = False,
    object_info_path: str | None = None,
) -> dict[str, Any]:
    """交付或提交前校验工作流。Check UI validity and submission blockers. Inspect can_submit, output_nodes, warnings and optional linework_advice (non-blocking)."""
    return validate_workflow(workflow_path, object_info_path, refresh_schema)


def apply_comfyui_workflow_patch(
    workflow_path: str,
    operations: list[Operation],
    out_path: str | None = None,
    base_hash: str | None = None,
    overwrite: bool = False,
    refresh_schema: bool = False,
    object_info_path: str | None = None,
    create: bool = False,
    draft: bool = False,
    auto_layout: bool = False,
) -> dict[str, Any]:
    """新建或修改工作流、增删节点、设置参数和连线。Edit draggable ComfyUI 0.4 JSON. Use create=true for a new workflow_path.
    For custom designs plan_comfyui_workflow(graph=...) can supply validated operations.
    auto_layout=true arranges and groups a new canvas, replacing any supplied positions.
    For creation use a bare filename like portrait.json for ComfyUI's workflows
    folder unless another directory was requested. Reuse output_path for edits.
    Use numeric string IDs and optional pos=[x,y]. draft=true allows incomplete
    wiring and pending seeds. Omit seed/noise_seed to defer. set_seeds with
    seed="random" or a safe integer fills pending controls with one fixed value;
    scope="all" also replaces existing unlinked seeds.
    add_node and set_parameters accept values (or inputs), including control_after_generate.
    add_node accepts title and pos. Use set_title with title, move with pos.
    add_node inputs can include [source_id, zero_based_slot]. connect replaces an
    input. Use disconnect before changing a link to a literal. Validate the final
    graph as a batch. Edits default to .edited.json. Pass base_hash to guard edits.
    """
    if auto_layout and not create:
        raise ValueError("auto_layout is only available for new graphs")
    return apply_workflow_patch(
        layout_roles={} if auto_layout else None,
        create=create,
        draft=draft,
        workflow_path=workflow_path,
        operations=operations,
        out_path=out_path,
        base_hash=base_hash,
        overwrite=overwrite,
        object_info_path=object_info_path,
        refresh_schema=refresh_schema,
    )


def register(mcp: FastMCP) -> None:
    mcp.tool(name="auto_connect_comfyui_workflow")(auto_connect_workflow)
    mcp.tool()(generate_comfyui_pose)
    mcp.tool()(duplicate_workflow)
    mcp.tool()(compose_sdxl_workflow)
    mcp.tool()(compose_comfyui_region_repair)
    mcp.tool()(insert_comfyui_lora)
    mcp.tool()(insert_comfyui_controlnet)
    mcp.tool()(search_comfyui_nodes)
    mcp.tool()(get_comfyui_node_schema)
    mcp.tool()(get_comfyui_workflow)
    mcp.tool()(validate_comfyui_workflow)
    mcp.tool()(apply_comfyui_workflow_patch)


def register_canvas(mcp: FastMCP) -> None:
    mcp.tool()(get_comfyui_canvas)
    mcp.tool()(patch_comfyui_canvas)
    mcp.tool()(list_comfyui_canvas_backups)
    mcp.tool()(restore_comfyui_canvas)
