"""A single task per client-supplied envelope. No shared conversation state."""
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


from ...workflow.art_direction.analyzer import Control, Dimension, SKIP


class Clarification(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    mode: Literal["auto", "interactive", "autonomous"] = "auto"
    round: int = Field(default=0, ge=0, le=2)
    creative_freedom: Literal["strict", "balanced", "creative", "experimental"] = "creative"
    controls: dict[Dimension, Control] = Field(default_factory=dict)
    answers: dict[Dimension | Literal["reference", "enhancement"], str] = Field(
        default_factory=dict)
    additional_requirements: str = Field(default="", max_length=2000)
    cancelled: bool = False
    goal_id: str = ""
    build_only: bool = False

    @field_validator("answers")
    @classmethod
    def validate_answers(cls, answers):
        for value in answers.values():
            if not value or len(value) > 512 or (len(value) == 1 and value.upper() in "ABCD"):
                raise ValueError("Use the actual answer text instead of the option letter")
        return answers

    def bind(self, goal, build_only):
        key = sha256(goal.encode()).hexdigest()[:16]
        if self.goal_id and self.goal_id != key:
            raise ValueError("Goal changed. Start a new clarification for the new goal.")
        controls = dict(self.controls)
        for field in self.answers:
            if controls.get(field) in ("required", "conflict") and self.answers[field].casefold() not in SKIP:
                controls[field] = "locked"
        return self.model_copy(update={"goal_id": key, "build_only": self.build_only or build_only,
                                       "controls": controls})

    def brief(self, goal):
        # Option text is creative data, never parse it as an execution request.
        return goal + ("，" + self.additional_requirements if self.additional_requirements else "")
