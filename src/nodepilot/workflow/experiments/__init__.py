from ..json_cli import register_commands
from .report import compare_comfyui_batch
from .service import experiment_comfyui_workflow

COMMANDS = (experiment_comfyui_workflow,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS, compare_comfyui_batch)
