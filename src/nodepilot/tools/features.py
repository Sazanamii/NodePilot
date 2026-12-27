"""MCP tool exposure is resolved once per server startup."""

import os
import sys
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ImageQuality(_Settings):
    enabled: bool = True
    python_check: bool = True
    vision_review: bool = False


class Optimization(_Settings):
    enabled: bool = False
    auto_regenerate: bool = False


class BatchGeneration(_Settings):
    enabled: bool = True
    canvas: bool = True


class Features(_Settings):
    inventory: bool = True
    workflow_planner: bool = True
    workflow_editor: bool = True
    dependencies: bool = True
    canvas_bridge: bool = True
    lora_training: bool = True
    batch_generation: BatchGeneration = Field(default_factory=BatchGeneration)
    execution: bool = True
    supervisor: bool = True
    experiments: bool = True
    diagnostics: bool = True
    layout: bool = True
    resources: bool = True
    model_capabilities: bool = True
    experience: bool = True
    subgraphs: bool = True
    image_quality: ImageQuality = Field(default_factory=ImageQuality)
    optimization: Optimization = Field(default_factory=Optimization)

    @property
    def can_optimize(self) -> bool:
        quality = self.image_quality
        return (self.optimization.enabled and self.optimization.auto_regenerate and self.execution
                and quality.enabled and quality.python_check and quality.vision_review)


class _Config(_Settings):
    features: Features


class _UniqueKeys(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise ValueError("Duplicate configuration keys")
        return result


def feature_path() -> Path | None:
    explicit = os.environ.get("NODEPILOT_FEATURES_PATH")
    if explicit is not None:
        return Path(explicit).expanduser()
    source = Path(__file__).resolve().parents[2]
    candidates = [Path.cwd() / "features.yaml"]
    if source.name == "src":
        candidates.append(source.parent / "features.yaml")
    candidates.extend([source / "share/nodepilot/features.yaml",
                       Path(sys.prefix) / "share/nodepilot/features.yaml"])
    return next((path for path in candidates if path.is_file()), None)


def load_features() -> Features:
    path = feature_path()
    if path is None:
        return Features()
    try:
        data = yaml.load(path.read_text(encoding="utf-8-sig"), Loader=_UniqueKeys)
        return _Config.model_validate(data).features
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise ValueError(f"Invalid MCP feature configuration {path}: {exc}") from exc
