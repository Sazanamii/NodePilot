from ..json_cli import register_commands
from .service import layout_comfyui_workflow

COMMANDS = (layout_comfyui_workflow,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
