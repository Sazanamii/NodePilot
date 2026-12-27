"""Local technical checks. Warnings are observations, not aesthetic scores."""

from pathlib import Path
import re
from typing import Any, Literal

from .spatial import spatial_metrics

from PIL import Image, ImageFilter, ImageOps, ImageStat

from ..errors import WorkflowError


def load_image(path: str) -> Image.Image:
    source = Path(path).expanduser()
    try:
        if not source.is_file() or source.stat().st_size > 64 * 1024**2:
            raise WorkflowError("图片不存在或超过 64 MiB")
        with Image.open(source, formats=["PNG", "JPEG", "WEBP"]) as raw:
            if raw.width * raw.height > 32_000_000 or getattr(raw, "is_animated", False):
                raise WorkflowError("仅支持不超过 3200 万像素的静态图片")
            image = ImageOps.exif_transpose(raw)
            if image.has_transparency_data:
                rgba = image.convert("RGBA")
                image = Image.alpha_composite(Image.new("RGBA", image.size, "white"), rgba)
            return image.convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise WorkflowError("无法解码图片，请检查 PNG、JPEG 或 WebP 文件") from exc


def inspect_image(image, min_width=0, min_height=0, role="output"):
    if min_width < 0 or min_height < 0:
        raise WorkflowError("最低分辨率不能为负数")
    warnings = []
    if image.width < min_width or image.height < min_height:
        warnings.append(dict(code="low_resolution", message="图片尺寸低于指定下限"))
    gray = image.convert("L")
    gray.thumbnail((1024, 1024))
    stats = ImageStat.Stat(gray)
    histogram = gray.histogram()
    total = sum(histogram)
    dark = sum(histogram[:6]) / total
    bright = sum(histogram[250:]) / total
    edges = None
    if min(gray.size) > 2:
        interior = gray.filter(ImageFilter.FIND_EDGES).crop((1, 1, gray.width - 1, gray.height - 1))
        edges = round(ImageStat.Stat(interior).mean[0], 3)
    if role in ("pose", "mask", "input"):
        return dict(width=image.width, height=image.height, warnings=warnings,
                    metrics=dict(dark_fraction=round(dark, 4), bright_fraction=round(bright, 4)))
    if all(a == b for a, b in image.getextrema()):
        warnings.append(dict(code="solid_color", message="整张图片只有一种颜色"))
    elif max(dark, bright) >= 0.35:
        warnings.append(dict(code="dark_clipping" if dark > bright else "bright_clipping",
                             message="大面积接近纯黑或纯白，请结合光照意图复核"))
    elif edges is not None and edges < 1:
        warnings.append(dict(code="low_detail", message="边缘较少，请确认是否为刻意虚化或简洁画面"))
    return dict(width=image.width, height=image.height, warnings=warnings,
                metrics=dict(**spatial_metrics(gray), mean_luma=round(stats.mean[0], 2), edge_mean=edges,
                             dark_fraction=round(dark, 4), bright_fraction=round(bright, 4)))


def inspect_comfyui_images(image_paths: list[str], min_width: int = 0,
                           min_height: int = 0,
                           role: Literal["auto", "output", "pose", "mask", "input"] = "auto") -> dict[str, Any]:
    """Compare 1-16 local images. Auto detects pose/mask filename tokens.
    Set role explicitly for ambiguous names. Spatial metrics use the analysis_size
    grid (max 1024 px). Boundaries and shifts are clues, not proof of artifacts."""
    if not 1 <= len(image_paths) <= 16 or min(min_width, min_height) < 0:
        raise WorkflowError("请提供 1 至 16 张图片和非负的尺寸下限")
    results, errors = [], []
    for path in image_paths:
        kind = role
        if role == "auto":
            tokens = set(re.split(r"[^a-z0-9]+", Path(path).stem.lower()))
            kind = "mask" if "mask" in tokens else "pose" if tokens & {"pose", "openpose", "skeleton"} else "output"
        try:
            item = inspect_image(load_image(path), min_width, min_height, kind)
        except WorkflowError as exc:
            item = dict(warnings=[dict(code="unreadable_image", message=str(exc))])
        results.append(dict(path=path, role=kind, **item))
        errors.extend(dict(issue, field=path) for issue in item["warnings"])
    return dict(images=results, errors=errors, valid=not errors)
