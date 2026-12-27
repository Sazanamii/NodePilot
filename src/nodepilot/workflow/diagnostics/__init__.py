from ..json_cli import register_commands
from .service import diagnose_comfyui_stages, read_comfyui_diagnosis

COMMANDS = (diagnose_comfyui_stages, read_comfyui_diagnosis,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
