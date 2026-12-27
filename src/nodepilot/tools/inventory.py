from typing import Any

from mcp.server.fastmcp import FastMCP

from ..workflow.comfyui_info import query_comfyui_info


def get_comfyui_inventory(
    keyword: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Use this tool whenever the user asks about the local ComfyUI environment,
    installed custom nodes or plugins, base models/checkpoints, LoRAs, controlnet, upscale_models, vae and embeddings.
    model_status describes unfiltered local directories even with a keyword.
    Return a compact categorized inventory without starting ComfyUI. Use keyword
    to filter names when provided. Set refresh to true only when the user asks
    for latest, current, refreshed, or real-time results; otherwise reuse cache.
    """
    return query_comfyui_info(
        cached=not refresh,
        detail="compact",
        keyword=keyword,
    )


def register(mcp: FastMCP) -> None:
    mcp.tool()(get_comfyui_inventory)
