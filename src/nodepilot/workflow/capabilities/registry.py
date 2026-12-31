import re
from functools import lru_cache
from pathlib import Path

import yaml

from ..planner.assets import LOADERS, _family, _names
from ..workflow_editor.registry import NodeRegistry, asset_choices
from ..pose.maps import generated_map


@lru_cache(maxsize=1)
def catalog():
    return yaml.safe_load(Path(__file__).with_name("catalog.yaml").read_text("utf8"))


def check(registry, name, assets, pose=False):
    spec = catalog()[name]
    nodes = set(spec["nodes"])
    if name == "openpose" and not pose and not generated_map(assets.get("pose_image") or ""):
        nodes.add("OpenposePreprocessor")
    missing = sorted(nodes.difference(registry.nodes))
    result = dict(id=name, cost=spec["cost"], risk=spec["risk"], status="available")
    if missing:
        return dict(result, status="missing_nodes", missing=missing)
    role = spec.get("asset")
    if not role:
        return result
    loader, field = LOADERS[role]
    if asset_choices(registry.nodes[loader], field) is None:
        return dict(result, status="unverified", role=role)
    choices = _names(registry, role)
    chosen = assets.get(role)
    if chosen and chosen not in choices:
        return dict(result, status="missing_asset", role=role)
    viable = [v for v in choices if _family(v.casefold()) != "conflict"]
    if name == "openpose":
        viable = [v for v in viable if re.search("open[ _-]?pose", v, re.I)]
    if chosen:
        if _family(chosen.casefold()) == "conflict":
            return dict(result, status="incompatible", role=role)
        if chosen not in viable or _family(chosen.casefold()) == "unknown":
            return dict(result, status="unverified", role=role)
        return dict(result, evidence="filename")
    if not viable:
        return dict(result, status="missing_asset", role=role)
    return dict(result, status="needs_selection", role=role, candidates=viable[:3])


def discover(strategy, assets, path, pose=False):
    registry = NodeRegistry.load(path, False)
    keys = {k for k, v in strategy.art_direction.items() if v.state != "open"}
    ranked = sorted(catalog(), key=lambda key: (
        key not in strategy.selected, key != "text_to_image",
        -len(keys.intersection(catalog()[key]["dimensions"]))))
    return [check(registry, name, assets, pose) for name in ranked[:5]]
