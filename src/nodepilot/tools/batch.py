from mcp.server.fastmcp import FastMCP

from ..workflow.batch_generation import batch_generate_comfyui


def register(mcp: FastMCP) -> None:
    mcp.tool()(batch_generate_comfyui)
