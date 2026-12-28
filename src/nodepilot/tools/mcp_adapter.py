"""Keep FastMCP manager access here. The SDK owns decoding and validation."""
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from .catalog import error_payload


def registered(server):
    return server._tool_manager.list_tools()


async def dispatch(server, context, name, arguments):
    manager = server._tool_manager
    tool = manager.get_tool(name)
    if tool is None:
        return error_payload("tool_unavailable", tool=name, hint="Refresh the tool catalog.")
    try:
        return await manager.call_tool(name, arguments, context=context, convert_result=False)
    except ToolError as exc:
        # Do not turn errors raised inside a business function into input errors.
        cause = exc.__cause__
        model = getattr(getattr(tool, "fn_metadata", None), "arg_model", None)
        if not isinstance(cause, ValidationError) or cause.title != getattr(model, "__name__", None):
            raise
        first = cause.errors(include_input=False)[0]
        field = ".".join(map(str, first["loc"])) or "arguments"
        return error_payload("invalid_arguments", tool=name, field=field,
                             hint=first["msg"][:200])
