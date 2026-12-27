from typing import Any

from mcp.server.fastmcp import Context, FastMCP

from ..workflow.execution import get_job, submit_workflow
from ..workflow.execution.probe import probe_comfyui_workflow
from ..workflow.execution.progress import wait_for_job


async def wait_comfyui_job(ctx: Context, prompt_id: str, timeout_seconds: int = 300) -> dict[str, Any]:
    """Wait for an existing job. Reports node steps with MCP progress notifications.
    A client may detach before timeout_seconds. ComfyUI continues independently.
    Resume via get_comfyui_job(prompt_id). Timeout never cancels or resubmits. Returns history outputs or structured errors.
    """
    count = 0

    async def report(event):
        nonlocal count
        count += 1
        message = f"Node {event['node_id']}"
        if event["event"] == "progress":
            message += f" {event['value']}/{event['total']}"
        await ctx.report_progress(count, message=message)

    return await wait_for_job(prompt_id, timeout_seconds, report)


def register(mcp: FastMCP) -> None:
    mcp.tool()(probe_comfyui_workflow)
    mcp.tool()(wait_comfyui_job)
    mcp.tool(name="submit_comfyui_workflow")(submit_workflow)
    mcp.tool(name="get_comfyui_job")(get_job)
