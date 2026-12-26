from mcp.server.fastmcp import FastMCP

from ..workflow.dependencies import lock_comfyui_dependencies, verify_comfyui_dependencies


def register(mcp: FastMCP) -> None:
    mcp.tool()(lock_comfyui_dependencies)
    mcp.tool()(verify_comfyui_dependencies)
