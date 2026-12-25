from mcp.server.fastmcp import FastMCP

from ..workflow.execution import get_job, submit_workflow


def register(mcp: FastMCP) -> None:
    mcp.tool(name="submit_comfyui_workflow")(submit_workflow)
    mcp.tool(name="get_comfyui_job")(get_job)
