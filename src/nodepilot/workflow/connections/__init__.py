"""ComfyUI 节点连线管理。"""

from .node_connections import apply_connection, sync_connections
from .auto_connect import auto_connect_workflow

__all__ = ["apply_connection", "sync_connections", "auto_connect_workflow"]
