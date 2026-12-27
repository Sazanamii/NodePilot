from ..json_cli import register_commands
from .service import diagnose_comfyui_stages, read_comfyui_diagnosis

from .repair import plan_comfyui_diagnostic_repair, select_comfyui_variant

COMMANDS = (plan_comfyui_diagnostic_repair, select_comfyui_variant, diagnose_comfyui_stages, read_comfyui_diagnosis,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
