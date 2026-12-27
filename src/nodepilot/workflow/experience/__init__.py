from ..json_cli import register_commands
from .service import remember_comfyui_experiment, recall_comfyui_experience

COMMANDS = (remember_comfyui_experiment, recall_comfyui_experience,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
