from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .runtime.config import YamlConfigLoader
from .tools import register_tools
from .tools.discovery import INSTRUCTIONS


def create_server():
    settings = YamlConfigLoader().load()
    if settings.rollout == "off":
        server = FastMCP("nodepilot", instructions=INSTRUCTIONS)
        register_tools(server)
        return server
    from .tools.runtime import RuntimeMCP

    server = RuntimeMCP(settings, Path(".nodepilot/runtime"))
    register_tools(server)
    server.ready()
    return server


mcp = create_server()


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
