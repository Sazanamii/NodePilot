"""Build a separate pixel-space repair workflow for a reviewed output image."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

from ..errors import WorkflowError
from ..parameters import load_presets, resolve_sampling
from ..parameters.resolver import sampling_profile
from ..image_quality.analysis import load_image
from ..pose.maps import input_dir
from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry
from ..workflow_editor.storage import _write_json_atomic, new_workflow_path
from .builder import Graph


def compose_comfyui_region_repair(
    image_path: str, checkpoint: str, prompt: str, box: list[float],
    workflow_path: str, negative: str = "", seed: int = 42, denoise: float = 0.35,
    feather: int = 24, apply: bool = False, image_hash: str | None = None,
    object_info_path: str | None = None,
) -> dict[str, Any]:
    """After visual review, repair a localized defect in a saved image with a standalone
    SDXL checkpoint. Supply a padded normalized [left, top, right, bottom] box and
    describe the desired crop. Preview first, then pass image_hash and apply=true.
    Writes a new UI workflow and PNG input only on apply. No submission or LoRA replay.
    """
    if len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
        raise WorkflowError("Expected normalized [left, top, right, bottom]")
    if not prompt.strip() or not 0 < denoise <= 1 or not 0 <= seed < 2**53:
        raise WorkflowError("Check crop prompt, denoise and seed")
    path = new_workflow_path(workflow_path)
    if path.exists() or path.suffix.lower() != ".json":
        raise WorkflowError("Choose a new .json workflow filename")
    source = load_image(image_path)
    buf = BytesIO()
    source.save(buf, format="PNG")
    data = buf.getvalue()
    digest = sha256(data).hexdigest()
    if (apply or image_hash is not None) and digest != image_hash:
        raise WorkflowError("Preview the current image first and pass its image_hash")
    name = f"nodepilot-repair-{digest[:24]}.png"
    x, y, right, bottom = [round(v * source.size[i % 2]) for i, v in enumerate(box)]
    w, h = right-x, bottom-y
    if min(w,h) < 64 or not 0 <= feather <= min(w,h) // 2:
        raise WorkflowError("Use a crop at least 64px on each side and feather <= half its short side")
    scale = min(2, 1024 / max(w,h))
    tw, th = (round(side * scale / 8)*8 for side in (w,h))
    if min(tw, th) < 64:
        raise WorkflowError("Crop is too narrow for local sampling")
    graph = Graph()
    add = graph.add
    image = add("original", "LoadImage", 0, image=name)
    model = add("checkpoint", "CheckpointLoaderSimple", 0, ckpt_name=checkpoint)
    clip, vae = [model[0], 1], [model[0], 2]
    region = add("crop", "ImageCrop", 1, image=image, x=x, y=y, width=w, height=h)
    zoom = add("zoom", "ImageScale", 2, image=region, width=tw, height=th,
               upscale_method="bicubic", crop="disabled")
    latent = add("encode", "VAEEncode", 3, pixels=zoom, vae=vae)
    positive = add("positive", "CLIPTextEncode", 3, clip=clip, text=prompt)
    neg = add("negative", "CLIPTextEncode", 3, clip=clip, text=negative)
    config = load_presets()
    preset = sampling_profile(config, checkpoint).get("refine")
    if preset:
        params = resolve_sampling(config, preset=preset, user_params={"denoise": denoise})["sampler"]["values"]
    else:
        params = dict(steps=20, cfg=5.0, sampler_name="dpmpp_2m", scheduler="karras", denoise=denoise)
    local = add("repair", "KSampler", 4, model=model, positive=positive, negative=neg,
                latent_image=latent, seed=seed, **params)
    decoded = add("decode", "VAEDecode", 5, samples=local, vae=vae)
    patch = add("restore_size", "ImageScale", 6, image=decoded, width=w, height=h,
                upscale_method="area" if scale >= 1 else "bicubic", crop="disabled")
    mask = add("mask", "SolidMask", 5, width=w, height=h, value=1.0)
    soft = add("feather", "FeatherMask", 6, mask=mask, left=feather, right=feather,
               top=feather, bottom=feather)
    combined = add("blend", "ImageCompositeMasked", 7, destination=image, source=patch,
                   mask=soft, x=x, y=y, resize_source=False)
    add("output", "SaveImage", 8, images=combined, filename_prefix="NodePilot/repairs/" + digest[:12])
    registry = NodeRegistry.load(object_info_path, False)
    registry.include_input_image(name)
    candidate, _, errors = prepare_patch(WorkflowDocument(path, {}), graph.operations, registry)
    result = dict(status="blocked" if errors else "preview", errors=errors, image_hash=digest,
                  crop=[x,y,w,h], sampling_size=[tw,th], sampling=params, roles=graph.roles, output_path=None)
    if errors or not apply:
        return result
    target = input_dir() / name
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if target.is_symlink() or target.read_bytes() != data:
            raise WorkflowError("Input filename conflict")
    from ..layout.service import arrange
    arrange(candidate, graph.roles)
    _write_json_atomic(path, candidate.canvas, overwrite=False)
    return dict(result, status="saved", output_path=str(path), input_path=str(target),
                revision=candidate.revision)
