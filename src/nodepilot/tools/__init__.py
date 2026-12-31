from mcp.server.fastmcp import FastMCP

from . import discovery, batch, dependencies, editor, execution, inventory, planner, quality, supervisor, training
from ..workflow import experiments, diagnostics, layout, resources, model_capabilities, experience, subgraphs
from .features import Features, load_features


def register_tools(mcp: FastMCP, settings: Features | None = None) -> None:
    settings = settings if settings is not None else load_features()
    discovery.register(mcp)
    runs = settings.execution and settings.workflow_editor and settings.experiments
    metrics = settings.image_quality.enabled and settings.image_quality.python_check
    groups = (
        (settings.workflow_editor and settings.subgraphs, subgraphs),
        (settings.workflow_editor and settings.layout, layout),
        (settings.inventory and settings.model_capabilities, model_capabilities),
        (settings.execution and settings.resources, resources),
        (runs and settings.experience, experience),
        (runs, experiments),
    )
    for enabled, module in groups:
        if enabled:
            for tool in module.COMMANDS:
                mcp.tool()(tool)
    if settings.execution and settings.diagnostics and metrics:
        mcp.tool()(diagnostics.diagnose_comfyui_stages)
        mcp.tool()(diagnostics.read_comfyui_diagnosis)
        if runs:
            mcp.tool()(diagnostics.plan_comfyui_diagnostic_repair)
    if runs:
        mcp.tool()(diagnostics.select_comfyui_variant)
    if settings.execution and metrics and (runs or settings.batch_generation.enabled):
        mcp.tool()(experiments.compare_comfyui_batch)
    if settings.inventory:
        inventory.register(mcp)
    if settings.workflow_editor:
        editor.register(mcp)
    if settings.canvas_bridge:
        editor.register_canvas(mcp)
    if settings.dependencies:
        dependencies.register(mcp)
    if settings.workflow_planner:
        mcp.nodepilot_experience_enabled = runs and settings.experience
        planner.register(mcp)
    quality.register(mcp, settings)
    if settings.lora_training:
        training.register(mcp)
    if settings.execution:
        execution.register(mcp)
        if settings.canvas_bridge and settings.batch_generation.enabled and settings.batch_generation.canvas:
            batch.register(mcp)
        elif runs:
            batch.register_tracking(mcp)
    if settings.supervisor:
        supervisor.register(mcp)
