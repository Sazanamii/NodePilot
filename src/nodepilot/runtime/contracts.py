"""Shared immutable records. Only the integration owner changes this file."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

Mode = Literal["quick", "standard", "fine", "experiment"]
Detail = Literal["summary", "normal", "full"]
Resource = Literal[
    "llm_decisions",
    "vision_reviews",
    "auto_repair",
    "extra_images",
    "probe_runs",
    "variants",
    "gpu_seconds",
    "training_steps",
]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Task(Record):
    task_id: str = Field(min_length=1)
    mode: Mode
    build_only: bool = False
    requested_images: int = Field(default=0, ge=0)
    workflow_revision: str | None = None


class Action(Record):
    action_id: str = Field(min_length=1)
    tool: str
    origin: Literal["requested", "automatic", "internal"]
    parent_reservation: str | None = None
    arguments_fingerprint: str | None = None
    # A single operation may consume several resources atomically.
    cost: dict[Resource, NonNegativeInt] = Field(default_factory=dict)


class Decision(Record):
    status: Literal["allow", "deny", "stop", "pending"]
    reason: str
    reservation_id: str | None = None


class Outcome(Record):
    state: Literal["success", "failed", "unknown", "no_improvement", "cancelled"]
    workflow_revision: str | None = None
    repair_fingerprint: str | None = None
    goal_met: bool = False
    error_fingerprint: str | None = None
    batch_id: str | None = None
    job_id: str | None = None
    prompt_ids: tuple[str, ...] = ()


class Event(Record):
    task_id: str
    action_id: str
    tool: str
    elapsed_ms: int = Field(ge=0)
    state: str
    input_chars: int = Field(ge=0)
    output_chars: int = Field(ge=0)
    llm_decisions: NonNegativeInt = 0
    vision_reviews: NonNegativeInt = 0
    requested_images: NonNegativeInt = 0
    extra_images: NonNegativeInt = 0
    accepted: bool | None = None
    would_block: bool = False
    cache_hit: bool = False
    client_tokens: int | None = Field(default=None, ge=0)


class Settlement(Record):
    """Cumulative actual costs. Unknown submissions keep their entire hold."""

    outcome: Outcome
    actual: dict[Resource, NonNegativeInt]
    terminal_prompts: dict[str, str] = Field(default_factory=dict)
    submitted_images: NonNegativeInt = 0
    completed_images: NonNegativeInt = 0
    execution_ms: NonNegativeInt | None = None
    gpu_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
