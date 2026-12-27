"""Expose structured workflow operations to CLI using the same JSON as MCP."""
import json
from pathlib import Path
from pydantic import validate_call, ValidationError

from .errors import WorkflowError, run_with_errors


def _run(args):
    try:
        options = json.loads(Path(args.args_file).read_text(encoding="utf-8-sig")) if args.args_file else {}
        if not isinstance(options, dict):
            raise WorkflowError("Expected a JSON object")
        result = validate_call(args.operation)(**options)
    except (ValidationError, ValueError, TypeError) as exc:
        raise WorkflowError(str(exc)) from exc
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("status") in ("error", "blocked", "failed"))


def register_commands(subparsers, *operations):
    for operation in operations:
        parser = subparsers.add_parser(operation.__name__.replace("_", "-"), help=operation.__doc__)
        parser.add_argument("--args-file", help="JSON object with the MCP tool arguments")
        parser.set_defaults(operation=operation, handler=lambda args: run_with_errors(_run, args))
