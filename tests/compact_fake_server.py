"""Small stdio server used to verify compact forwarding preserves context features."""

from mcp import types
from mcp.server.fastmcp import Context, FastMCP

from nodepilot.runtime.hooks import sample
from nodepilot.tools.catalog import parse_tool_mode
from nodepilot.tools.compact import COMPACT_HINT, attach_catalog, compact_class, register_entries
from nodepilot.tools.discovery import INSTRUCTIONS


def main():
    mode = parse_tool_mode("compact")
    server = compact_class(FastMCP)("fake", instructions=INSTRUCTIONS + COMPACT_HINT)

    @server.tool()
    async def progress_echo(ctx: Context, text: str) -> dict:
        await ctx.report_progress(1, 2, "half")
        await ctx.report_progress(2, 2, "done")
        return {"echo": text}

    @server.tool()
    async def sample_echo(ctx: Context, text: str) -> dict:
        if not ctx.session.check_client_capability(types.ClientCapabilities(sampling={})):
            return {"status": "client_required"}
        reply = await sample(
            ctx.session,
            messages=[
                types.SamplingMessage(
                    role="user", content=types.TextContent(type="text", text=text)
                )
            ],
            max_tokens=16,
        )
        return {"status": "sampled", "text": reply.content.text}

    @server.tool()
    async def slow_wait() -> dict:
        return {"status": "slow"}

    attach_catalog(server, mode)
    register_entries(server)
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
