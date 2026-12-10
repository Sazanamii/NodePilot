from typing import Any

from mcp.server.fastmcp import FastMCP

from .features.comfyui_info import query_comfyui_info

mcp = FastMCP("nodepilot")


@mcp.tool()
def get_comfyui_inventory(
    keyword: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    """Use this tool whenever the user asks about the local ComfyUI environment,
    installed custom nodes or plugins, base models/checkpoints, or LoRAs.
    Return a compact categorized inventory without starting ComfyUI. Use keyword
    to filter names when provided. Set refresh to true only when the user asks
    for latest, current, refreshed, or real-time results; otherwise reuse cache.
    """
    return query_comfyui_info(
        cached=not refresh,
        detail="compact",
        keyword=keyword,
    )


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
