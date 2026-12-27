from ..json_cli import register_commands
from .service import extract_comfyui_subgraph, insert_comfyui_subgraph

COMMANDS = (extract_comfyui_subgraph, insert_comfyui_subgraph,)


def register(subparsers):
    register_commands(subparsers, *COMMANDS)
