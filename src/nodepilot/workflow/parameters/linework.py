"""Local linework comparison. Check explicit low-quality combinations."""

from ...knowledge.registry import lookup

CHECKPOINT = "animagine-xl-4.0-opt.safetensors"
RULE = lookup(CHECKPOINT)["forbidden"]
GUIDE = (
    "Animagine XL Opt 默认原生 1152×1728 同尺寸精修，第二轮 sgm_uniform、26 步、CFG 5、降噪 0.32。"
    "按构图指定宽高，姿态图尺寸优先。可手调，禁止 nearest-exact 放大 1.5 或 2 倍后用 0.32。"
)


def matches(name):
    return (lookup(name) or {}).get("checkpoint") == CHECKPOINT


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
        if kind == RULE["node"] and inputs.get("upscale_method") == RULE["method"]:
            scale = inputs.get("scale_by")
            if scale in RULE["scales"] and strength == RULE["denoise"]:
                notes.append(dict(node_id=key, reason="blocked_linework", advice=GUIDE))
            elif isinstance(scale, (int, float)) and scale >= 1.5 and strength <= .35:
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

def linework_errors(graph):
    return [dict(node_id=item["node_id"], field="denoise", code=item["reason"],
                 message=item["advice"]) for item in review_linework(graph)
            if item["reason"] == "blocked_linework"]
