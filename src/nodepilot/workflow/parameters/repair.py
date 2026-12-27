"""Build schema-checked choices only for invalid sampler widgets."""

from ..errors import WorkflowError
from ..workflow_editor.document import _is_link
from ..workflow_editor.validation import _editable_spec, _input_specs, _validate_value
from .preset_loader import load_presets
from .resolver import FIELDS, resolve_sampling, sampling_profile


def _model_presets(doc, node, config):
    link = node["inputs"].get("model")
    visited = set()
    while _is_link(link) and str(link[0]) not in visited:
        key = str(link[0])
        visited.add(key)
        source = doc.data.get(key, {})
        fields = source.get("inputs", {})
        checkpoint = fields.get("ckpt_name")
        if isinstance(checkpoint, str):
            profile = sampling_profile(config, checkpoint)
            matched = {profile.get("first"), profile.get("refine")}
            latent = node["inputs"].get("latent_image")
            if _is_link(latent):
                upstream = doc.data.get(str(latent[0]), {})
                if upstream.get("class_type") == "KSampler":
                    matched.add(profile.get("native_refine"))
                elif (upstream.get("class_type") == "LatentUpscaleBy"
                      and upstream["inputs"].get("upscale_method") == "nearest-exact"):
                    matched.add(profile.get("upscale_lines"))
            return matched
        link = fields.get("model")
    return set()


def parameter_options(doc, registry, errors):
    options = []
    presets = None
    for error in errors:
        key, field = error["node_id"], error["field"]
        if field not in FIELDS or error["code"] not in {
            "invalid_type", "invalid_choice", "below_minimum", "above_maximum"
        }:
            continue
        node = doc.data[key]
        kind = node["class_type"]
        if kind not in {"KSampler", "KSamplerAdvanced"}:
            continue
        spec = _input_specs(registry.nodes[kind])[field]
        current = node["inputs"][field]
        if not _editable_spec(spec) or _is_link(current):
            continue
        if presets is None:
            config = load_presets()
            resolve_sampling(config)  # Validate the preset structure before indexing it.
            sampling = config["sampling"]
            presets = {name: resolve_sampling(config, preset=name)["sampler"]["values"]
                       for name in sampling["presets"]}
            allowed = sampling["overridable"]
            specialized = {profile.get(stage) for profile in sampling.get("profiles", {}).values()
                           for stage in ("first", "refine", "native_refine", "upscale_lines")}
        if field not in allowed:
            continue
        meta = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
        candidates = []
        matched = _model_presets(doc, node, config)
        for name, values in presets.items():
            if name in specialized and name not in matched:
                continue
            if field in values:
                candidates.append((name, values[field]))
        if "default" in meta:
            candidates.append(("schema_default", meta["default"]))
        if field in {"scheduler", "sampler_name"}:
            entries = spec[0] if isinstance(spec[0], list) else meta.get("options", [])
            candidates.extend(("schema", value) for value in entries)
        seen = {}
        for origin, value in candidates:
            if type(value) not in (int, float, str) or _validate_value(key, field, value, spec):
                continue
            identity = (type(value), value)
            if identity not in seen:
                item = dict(choice=dict(node_id=key, field=field, value=value),
                            target=kind, error=error["code"], sources=[],
                            limits={k: meta[k] for k in ("min", "max") if k in meta})
                options.append(item)
                seen[identity] = item
            seen[identity]["sources"].append(origin)
    return options


def select_parameters(options, choices):
    updates = {}
    for choice in choices:
        if not any(choice == item["choice"] and
                   type(choice["value"]) is type(item["choice"]["value"]) for item in options):
            raise WorkflowError("Unavailable parameter choice")
        values = updates.setdefault(choice["node_id"], {})
        if choice["field"] in values:
            raise WorkflowError("Duplicate parameter choice")
        values[choice["field"]] = choice["value"]
    return [dict(op="set_parameters", node_id=key, values=values)
            for key, values in updates.items()]
