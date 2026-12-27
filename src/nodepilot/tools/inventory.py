from typing import Any

from mcp.server.fastmcp import FastMCP

from ..workflow.comfyui_info import query_comfyui_info
from ..workflow.parameters.linework import GUIDE, matches
from ..workflow.parameters.lora import with_lora_settings


def get_comfyui_inventory(
    keyword: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """查询本地模型、插件、LoRA 和生成建议。Use this tool whenever the user asks about the local ComfyUI environment,
    installed custom nodes or plugins, base models/checkpoints, LoRAs, controlnet, upscale_models, vae and embeddings.
    model_status describes unfiltered local directories even with a keyword.
    For custom wiring and effects use plan_comfyui_workflow with graph.
    See linework_guide for local anime outline settings and tradeoffs.
    For known LoRAs, lora_settings gives tested model/CLIP pairs for one checkpoint.
    Omit both strengths to use these in compose or insert. Use inspect_sdxl_compatibility
    with a keyword for training metadata and notes. Candidate triggers are optional.
    Return a compact categorized inventory without starting ComfyUI. Use keyword
    to filter names when provided. Set refresh to true only when the user asks
    for latest, current, refreshed, or real-time results; otherwise reuse cache.
    """
    result = query_comfyui_info(
        cached=not refresh,
        detail="compact",
        keyword=keyword,
    )
    if any(matches(name) for name in result.get("models", {}).get("base_models", [])):
        result = dict(result, linework_guide=GUIDE)
    return with_lora_settings(result, refresh=refresh)


def register(mcp: FastMCP) -> None:
    mcp.tool()(get_comfyui_inventory)
