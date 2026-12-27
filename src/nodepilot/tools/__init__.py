from mcp.server.fastmcp import FastMCP

from . import batch, dependencies, editor, execution, inventory, planner, quality, supervisor, training
from ..workflow import experiments
from ..workflow import diagnostics
from ..workflow import layout
from ..workflow import resources
from ..workflow import model_capabilities
from ..workflow import experience
from ..workflow import subgraphs
from .features import Features, load_features


def register_tools(mcp: FastMCP, settings: Features | None = None) -> None:
    settings = settings if settings is not None else load_features()
    if settings.workflow_editor:
        for tool in subgraphs.COMMANDS:
            mcp.tool()(tool)
    if settings.workflow_editor and settings.execution:
        for tool in experience.COMMANDS:
            mcp.tool()(tool)
    if settings.inventory:
        for tool in model_capabilities.COMMANDS:
            mcp.tool()(tool)
    if settings.execution:
        for tool in resources.COMMANDS:
            mcp.tool()(tool)
    if settings.workflow_editor:
        for tool in layout.COMMANDS:
            mcp.tool()(tool)
    if settings.execution and settings.image_quality.enabled and settings.image_quality.python_check:
        for tool in diagnostics.COMMANDS:
            mcp.tool()(tool)
    if settings.execution and settings.image_quality.enabled and settings.image_quality.python_check:
        mcp.tool()(experiments.compare_comfyui_batch)
    if settings.execution and settings.workflow_editor:
        for tool in experiments.COMMANDS:
            mcp.tool()(tool)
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
        elif settings.workflow_editor:
            batch.register_tracking(mcp)
    if settings.supervisor:
        supervisor.register(mcp)
