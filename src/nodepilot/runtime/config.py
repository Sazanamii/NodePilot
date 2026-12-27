"""Schema only. Loading is a future integration step."""
from typing import Literal, Protocol

from pydantic import NonNegativeInt, PositiveInt, model_validator

from .contracts import Detail, Mode, Record


class Limits(Record):
    max_llm_decisions: NonNegativeInt
    max_vision_reviews: NonNegativeInt
    max_auto_repair: NonNegativeInt
    max_extra_images: NonNegativeInt
    max_probe_runs: NonNegativeInt
    max_variants: NonNegativeInt


class ContextSettings(Record):
    default_detail: Detail
    max_return_chars: PositiveInt
    max_node_candidates: PositiveInt


class CacheSettings(Record):
    inventory: bool
    node_schema: bool
    workflow_summary: bool


class StopSettings(Record):
    stop_on_success: bool
    stop_on_no_improvement: bool
    stop_on_repeated_error: bool


class SamplingSettings(Record):
    pilot_images: NonNegativeInt
    max_sample_images: NonNegativeInt


class TelemetrySettings(Record):
    enabled: bool
    retention_days: PositiveInt


class RuntimeSettings(Record):
    version: Literal[1]
    rollout: Literal["off", "observe", "enforce"]
    default_mode: Mode
    modes: dict[Mode, Limits]
    context: ContextSettings
    cache: CacheSettings
    stopping: StopSettings
    sampling: SamplingSettings
    telemetry: TelemetrySettings

    @model_validator(mode="after")
    def complete_modes(self):
        if len(self.modes) != 4:
            raise ValueError("All four modes must be configured")
        return self


class RuntimeFile(Record):
    runtime: RuntimeSettings


class ConfigLoader(Protocol):
    def load(self, path: str | None = None) -> RuntimeSettings: ...
