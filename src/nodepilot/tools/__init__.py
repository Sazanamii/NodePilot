from mcp.server.fastmcp import FastMCP

from . import dependencies, editor, execution, inventory, planner, quality, supervisor, training


def register_tools(mcp: FastMCP) -> None:
    inventory.register(mcp)
    editor.register(mcp)
    dependencies.register(mcp)
    planner.register(mcp)
    quality.register(mcp)
    training.register(mcp)
    execution.register(mcp)
    supervisor.register(mcp)
