from mcp.server.fastmcp import FastMCP

from ..workflow.image_quality import inspect_comfyui_images


def register(mcp: FastMCP) -> None:
    mcp.tool()(inspect_comfyui_images)
