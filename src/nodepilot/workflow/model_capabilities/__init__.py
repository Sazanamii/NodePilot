from ..json_cli import register_commands
from .service import inspect_sdxl_compatibility

COMMANDS = (inspect_sdxl_compatibility,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
