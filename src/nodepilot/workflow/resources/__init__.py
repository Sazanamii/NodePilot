from ..json_cli import register_commands
from .service import plan_comfyui_resources

COMMANDS = (plan_comfyui_resources,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
