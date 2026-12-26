from mcp.server.fastmcp import FastMCP

from . import batch, dependencies, editor, execution, inventory, planner, quality, supervisor, training
from .features import Features, load_features


def register_tools(mcp: FastMCP, settings: Features | None = None) -> None:
    settings = settings if settings is not None else load_features()
    if settings.inventory:
        inventory.register(mcp)
    if settings.workflow_editor:
        editor.register(mcp)
    if settings.canvas_bridge:
        editor.register_canvas(mcp)
    if settings.dependencies:
        dependencies.register(mcp)
    if settings.workflow_planner:
        planner.register(mcp)
    quality.register(mcp, settings)
    if settings.lora_training:
        training.register(mcp)
    if settings.execution:
        execution.register(mcp)
        if settings.canvas_bridge and settings.batch_generation.enabled and settings.batch_generation.canvas:
            batch.register(mcp)
    if settings.supervisor:
        supervisor.register(mcp)
