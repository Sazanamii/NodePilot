from mcp.server.fastmcp import FastMCP

from ..workflow.batch_generation.tracking import (list_comfyui_batches, get_comfyui_batch_status,
                                                  cancel_comfyui_batch, retry_failed_generations)
from ..workflow.batch_generation import batch_generate_comfyui


def register(mcp: FastMCP) -> None:
    mcp.tool()(batch_generate_comfyui)
    register_tracking(mcp)


def register_tracking(mcp):
    for tool in (list_comfyui_batches, get_comfyui_batch_status, cancel_comfyui_batch, retry_failed_generations):
        mcp.tool()(tool)
