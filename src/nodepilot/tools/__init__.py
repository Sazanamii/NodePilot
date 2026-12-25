from mcp.server.fastmcp import FastMCP

from . import editor, execution, inventory, training


def register_tools(mcp: FastMCP) -> None:
    inventory.register(mcp)
    editor.register(mcp)
    training.register(mcp)
    execution.register(mcp)
