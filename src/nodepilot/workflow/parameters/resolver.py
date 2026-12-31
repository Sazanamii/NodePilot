"""按采样阶段选择预设，合并允许的覆盖项并保留字段来源。"""

import math
from pathlib import PureWindowsPath

from ...knowledge.registry import lookup
from ..errors import WorkflowError

FIELDS = {"steps", "cfg", "sampler_name", "scheduler", "denoise"}


def _merge(presets, name, allowed, agent, user, *, protect=False):
    if not isinstance(name, str) or not isinstance(presets.get(name), dict):
        raise WorkflowError(f"找不到有效的采样预设 {name}")
    values = {}
    sources = {}
    layers = [("preset", presets[name]), ("agent", agent)]
    if protect:
        layers.reverse()
    for label, layer in [*layers, ("user", user)]:
        if layer is None:
            continue
        if not isinstance(layer, dict):
            raise WorkflowError(f"{label} 参数必须为对象")
        for key, value in layer.items():
            if key not in FIELDS or (label != "preset" and key not in allowed):
                raise WorkflowError(f"{label} 不允许设置采样字段 {key}")
            if key == "steps":
                valid = type(value) is int and value > 0
            elif key in ("cfg", "denoise"):
                valid = type(value) in (int, float) and math.isfinite(value)
                if key == "denoise":
                    valid = valid and 0 <= value <= 1
            else:
                valid = isinstance(value, str) and bool(value.strip())
            if not valid:
                raise WorkflowError(f"{label} 的 {key} 参数无效")
            values[key] = value
            sources[key] = label
    for key in sorted(FIELDS - values.keys()):
        sources[key] = "node_default"
    return {"preset": name, "values": values, "sources": sources}


def sampling_profile(config, checkpoint):
    profiles = config.get("sampling", {}).get("profiles", {})
    if not isinstance(profiles, dict):
        raise WorkflowError("sampling.profiles 必须为对象")
    name = PureWindowsPath(checkpoint or "").name.casefold()
    profile = profiles.get(name, {})
    if not isinstance(profile, dict) or type(profile.get("two_pass", False)) is not bool:
        raise WorkflowError(f"无效的底模采样配置 {name}")
    return profile


def resolve_sampling(config: dict, *, checkpoint=None, guided=False, two_pass=False, preset=None,
                     agent_params=None, user_params=None, refine_preset=None,
                     refine_agent_params=None, refine_user_params=None,
                     refinement_profile="refine") -> dict:
    """匹配底模时保护已选方案，显式预设和用户参数可覆盖。其余底模按场景选择。"""
    if not two_pass and any(v is not None for v in (
        refine_preset, refine_agent_params, refine_user_params
    )):
        raise WorkflowError("设置二次采样参数时需要启用二次采样或 native_refine")
    profile = sampling_profile(config, checkpoint)
    protect_first = preset is None and bool(profile.get("first"))
    default_refine = profile.get(refinement_profile) or profile.get("refine")
    protect_refine = refine_preset is None and bool(default_refine)
    if protect_first:
        preset = profile["first"]

    if two_pass and protect_refine:
        refine_preset = default_refine

    mode = "controlnet" if guided else "two_pass" if two_pass else "txt2img"
    try:
        sampling = config["sampling"]
        modes = config["strategy"]["modes"]
        presets = sampling["presets"]
        allowed = sampling["overridable"]
        first = modes[mode]["sampler_preset"] if preset is None else preset
        if two_pass and refine_preset is None:
            refine_preset = modes["two_pass"]["second_sampler_preset"]
    except (KeyError, TypeError) as exc:
        raise WorkflowError(f"采样预设或模式配置不完整: {exc}") from exc
    if (sampling.get("node") != "KSampler" or not isinstance(presets, dict)
            or not isinstance(allowed, list) or not all(isinstance(k, str) and k in FIELDS for k in allowed)):
        raise WorkflowError("请检查 sampling.node、presets 和 overridable")
    result = {"sampler": _merge(presets, first, allowed, agent_params, user_params,
                                protect=protect_first)}
    if two_pass:
        result["refine"] = _merge(presets, refine_preset, allowed,
                                  refine_agent_params, refine_user_params, protect=protect_refine)
    card = lookup(checkpoint)
    if card:
        # Preserve per-field source labels. Local preset values can be customized.
        result["knowledge"] = dict(checkpoint=card["checkpoint"], match=card["match"],
                                   evidence=card["evidence"],
                                   profile_stages=[k for k, active in (
                                       ("sampler", protect_first), ("refine", two_pass and protect_refine)
                                   ) if active])
    return result
