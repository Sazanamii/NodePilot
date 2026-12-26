from mcp.server.fastmcp import FastMCP

from ..supervisor.repair import repair_workflow
from ..supervisor import review_workflow_result


def register(mcp: FastMCP) -> None:
    mcp.tool(name="repair_comfyui_workflow")(repair_workflow)
    mcp.tool()(review_workflow_result)
