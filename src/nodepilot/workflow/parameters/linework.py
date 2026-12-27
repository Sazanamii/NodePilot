"""Local linework comparison. Advisory only for existing graphs."""

from pathlib import PureWindowsPath

CHECKPOINT = "animagine-xl-4.0-opt.safetensors"
GUIDE = (
    "Animagine XL Opt 单种子人像对照。线条优先时先看原生尺寸，"
    "同尺寸精修用 linework=true、native_refine=true，1152×1728 下 0.32 保形较好，beta 0.65 会重画表情。nearest-exact 放大 1.5 倍时，"
    "0.50 比 0.32 线条更连贯，但会改动纹理。保真优先时保留低降噪。"
)


def matches(name):
    return isinstance(name, str) and PureWindowsPath(name).name.casefold() == CHECKPOINT


def wants_lines(subject, preference):
    if preference is not None:
        return preference
    text = subject.casefold()
    if any(term in text for term in ("soft edges", "watercolor", "水彩", "柔焦", "soft focus")):
        return False
    return any(term in text for term in (
        "lineart", "line art", "clean lines", "crisp lines", "sharp lines", "线条清晰", "清晰线条", "线稿",
    ))


def review_linework(graph):
    """Trace sampler inputs by link, independently of node IDs or titles."""
    def source(node, field):
        link = node.get("inputs", {}).get(field)
        if isinstance(link, list) and len(link) == 2:
            return graph.get(str(link[0]), {})
        return {}

    notes = []
    for key, sampler in graph.items():
        if sampler.get("class_type") != "KSampler":
            continue
        model = source(sampler, "model")
        seen = set()
        while model.get("class_type") in ("LoraLoader", "LoraLoaderModelOnly") and id(model) not in seen:
            seen.add(id(model))
            model = source(model, "model")
        if not matches(model.get("inputs", {}).get("ckpt_name")):
            continue
        latent = source(sampler, "latent_image")
        inputs = latent.get("inputs", {})
        strength = sampler["inputs"].get("denoise")
        if not isinstance(strength, (float, int)):
            continue
        kind = latent.get("class_type")
        if kind == "LatentUpscaleBy" and inputs.get("upscale_method") == "nearest-exact":
            scale = inputs.get("scale_by")
            if isinstance(scale, (int, float)) and scale >= 1.5 and strength <= .35:
                notes.append(dict(node_id=key, reason="latent_upscale_low_denoise", advice=GUIDE))
        elif kind in ("VAEEncode", "VAEEncodeTiled"):
            resize = source(latent, "pixels")
            if (resize.get("class_type") in ("ImageScale", "ImageScaleBy")
                    and resize.get("inputs", {}).get("upscale_method") == "bicubic"
                    and source(resize, "image").get("class_type") in ("VAEDecode", "VAEDecodeTiled")
                    and strength <= .35):
                notes.append(dict(node_id=key, reason="bicubic_vae_roundtrip",
                                  advice="双三次缩放与 VAE 回编码可能柔化细线。线稿优先时对照原生尺寸，水彩可保留。"))
    return notes
