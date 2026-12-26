from dataclasses import dataclass
from typing import Any, Literal

Workflow = Literal["comfyui_info", "workflow_editor", "parameters", "connections",
                   "execution", "image_quality", "lora_training"]


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    node_id: str = ""
    field: str = ""

    @classmethod
    def from_error(cls, error: Any) -> "Issue":
        if not isinstance(error, dict):
            return cls("unknown_error", str(error)[:500])
        return cls(
            str(error.get("code") or "unknown_error"),
            str(error.get("message", ""))[:500],
            str(error.get("node_id", "")),
            str(error.get("field", "")),
        )
