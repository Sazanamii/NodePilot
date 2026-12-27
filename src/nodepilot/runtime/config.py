"""Runtime settings and explicit YAML loading."""

from typing import Literal, Protocol

from pydantic import Field, NonNegativeInt, PositiveInt, model_validator

from .contracts import Detail, Mode, Record


class Limits(Record):
    max_llm_decisions: NonNegativeInt
    max_vision_reviews: NonNegativeInt
    max_auto_repair: NonNegativeInt
    max_extra_images: NonNegativeInt
    max_probe_runs: NonNegativeInt
    max_variants: NonNegativeInt
    max_gpu_seconds: NonNegativeInt
    max_training_steps: NonNegativeInt
    max_probe_nodes: NonNegativeInt


class ContextSettings(Record):
    default_detail: Detail
    max_return_chars: PositiveInt = Field(ge=160)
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

    @model_validator(mode="before")
    @classmethod
    def migrate_legacy_limits(cls, raw):
        """Original v1 files had none of the three extended limits. Never alter disk."""
        runtime = raw.get("runtime") if isinstance(raw, dict) else None
        if not isinstance(runtime, dict) or runtime.get("version") != 1:
            return raw
        modes = runtime.get("modes")
        extra = {"max_gpu_seconds": 0, "max_training_steps": 0, "max_probe_nodes": 0}
        if not isinstance(modes, dict) or any(
            not isinstance(row, dict) or extra.keys() & row.keys() for row in modes.values()
        ):
            return raw
        migrated = {name: {**extra, **row} for name, row in modes.items()}
        return {**raw, "runtime": {**runtime, "modes": migrated}}


class ConfigLoader(Protocol):
    def load(self, path: str | None = None) -> RuntimeSettings: ...


class YamlConfigLoader:
    def load(self, path: str | None = None) -> RuntimeSettings:
        import os
        import sys
        from pathlib import Path

        import yaml

        class UniqueKeys(yaml.SafeLoader):
            def construct_mapping(self, node, deep=False):
                mapping = super().construct_mapping(node, deep)
                if len(mapping) != len(node.value):
                    raise ValueError("Duplicate runtime configuration keys")
                return mapping

        explicit = path if path is not None else os.getenv("NODEPILOT_RUNTIME_PATH")
        root = Path(__file__).resolve().parents[2]
        candidates = [Path.cwd() / "runtime.yaml"]
        if root.name == "src":
            candidates.append(root.parent / "runtime.yaml")
        candidates.extend(
            base / "share/nodepilot/runtime.yaml" for base in (root, Path(sys.prefix))
        )
        selected = (
            Path(explicit).expanduser()
            if explicit is not None
            else next((p for p in candidates if p.is_file()), None)
        )
        if selected is None:
            # No policy file: fail closed for automatic work if later enabled.
            zero = Limits(**dict.fromkeys(Limits.model_fields, 0))
            return RuntimeSettings(
                version=1,
                rollout="off",
                default_mode="standard",
                modes=dict.fromkeys(("quick", "standard", "fine", "experiment"), zero),
                context=ContextSettings(
                    default_detail="summary", max_return_chars=3000, max_node_candidates=5
                ),
                cache=CacheSettings(inventory=False, node_schema=False, workflow_summary=False),
                stopping=StopSettings(
                    stop_on_success=True, stop_on_no_improvement=True, stop_on_repeated_error=True
                ),
                sampling=SamplingSettings(pilot_images=0, max_sample_images=0),
                telemetry=TelemetrySettings(enabled=False, retention_days=30),
            )
        try:
            data = yaml.load(selected.read_text(encoding="utf-8-sig"), Loader=UniqueKeys)
            return RuntimeFile.model_validate(data).runtime
        except (OSError, ValueError, yaml.YAMLError) as exc:
            raise ValueError(f"Invalid runtime configuration {selected}: {exc}") from exc
