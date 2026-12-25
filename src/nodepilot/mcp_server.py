from mcp.server.fastmcp import FastMCP

from .tools import register_tools

mcp = FastMCP("nodepilot")
register_tools(mcp)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
