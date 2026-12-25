from mcp.server.fastmcp import FastMCP

from ..workflow import lora_training


def register(mcp: FastMCP) -> None:
    mcp.tool()(lora_training.list_lora_templates)
    mcp.tool()(lora_training.plan_lora_training)
    mcp.tool()(lora_training.start_lora_training)
    mcp.tool()(lora_training.get_lora_job)
