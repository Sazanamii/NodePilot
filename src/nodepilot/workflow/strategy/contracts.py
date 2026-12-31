from pydantic import BaseModel, ConfigDict, Field

from ..art_direction.analyzer import Control, Dimension


class Direction(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    state: Control
    value: str | None = Field(default=None, min_length=1, max_length=512)


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    art_direction: dict[Dimension, Direction] = Field(default_factory=dict)
    selected: list[str] = Field(default_factory=list, max_length=12)
    preview_only: bool = False
    include_history: bool = False
