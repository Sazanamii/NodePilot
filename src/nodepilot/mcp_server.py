from pathlib import Path
import os

from mcp.server.fastmcp import FastMCP

from .runtime.config import YamlConfigLoader
from .tools import register_tools
from .tools.catalog import parse_tool_mode
from .tools.compact import COMPACT_HINT, attach_catalog, compact_class, register_entries
from .tools.discovery import INSTRUCTIONS


def create_server():
    mode = parse_tool_mode()
    policy = os.environ.get("NODEPILOT_ORCHESTRATION", "guided")
    if policy not in ("guided", "strict"):
        raise ValueError("NODEPILOT_ORCHESTRATION must be guided or strict")
    settings = YamlConfigLoader().load()
    instructions = INSTRUCTIONS + (COMPACT_HINT if mode == "compact" else "")
    if policy == "strict":
        instructions += " Strict build session: only nodepilot_start flow can create and validate files. No GPU."
    if settings.rollout == "off":
        base = compact_class(FastMCP) if mode == "compact" or policy == "strict" else FastMCP
        server = base("nodepilot", instructions=instructions)
    else:
        from .tools.runtime import RuntimeMCP

        base = compact_class(RuntimeMCP) if mode == "compact" or policy == "strict" else RuntimeMCP
        server = base(settings, Path(".nodepilot/runtime"), instructions=instructions)
    server.strict_build = policy == "strict"
    register_tools(server)
    attach_catalog(server, mode)
    if mode == "compact":
        register_entries(server)
    if settings.rollout != "off":
        server.ready()
    return server


mcp = create_server()


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
