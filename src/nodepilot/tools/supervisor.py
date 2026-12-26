from mcp.server.fastmcp import FastMCP

from ..supervisor import review_workflow_result


def register(mcp: FastMCP) -> None:
    mcp.tool()(review_workflow_result)
