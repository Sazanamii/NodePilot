import os
from pathlib import Path
from typing import Any

from .scan import collect_comfyui_info
from .snapshot import SNAPSHOT_JSON, ComfyUIInfoError, save_snapshot, load_snapshot


def _cache_matches_root(report: dict[str, Any], root: str | Path) -> bool:
    requested_root = Path(root).expanduser().resolve()
    cached_root = Path(report["comfyui_root"]).resolve()
    return os.path.normcase(str(cached_root)) == os.path.normcase(str(requested_root))


def _matches_keyword(keyword: str | None, *values: str | None) -> bool:
    if not keyword:
        return True
    folded_keyword = keyword.casefold()
    return any(folded_keyword in (value or "").casefold() for value in values)


def _build_view(
    report: dict[str, Any], detail: str, state: str, keyword: str | None
) -> dict[str, Any]:
    if detail == "summary":
        return {
            "schema_version": report["schema_version"],
            "generated_at": report["generated_at"],
            "comfyui_root": report["comfyui_root"],
            "summary": report["summary"],
            "warnings": report["warnings"],
            "snapshot": str(SNAPSHOT_JSON) if report["comfyui_root"] else None,
            "snapshot_state": state,
        }
    if detail == "compact":
        return {
            "schema_version": report["schema_version"],
            "generated_at": report["generated_at"],
            "comfyui_root": report["comfyui_root"],
            "keyword": keyword,
            "plugins": [
                {
                    "name": plugin["name"],
                    "enabled": plugin["enabled"],
                    "version": plugin["version"],
                }
                for plugin in report["plugins"]
                if _matches_keyword(
                    keyword, plugin["name"], plugin["display_name"]
                )
            ],
            "models": {
                "base_models": [
                    model["relative_path"]
                    for model in report["models"]["base_models"]
                    if _matches_keyword(keyword, model["name"])
                ],
                "loras": [
                    model["relative_path"]
                    for model in report["models"]["loras"]
                    if _matches_keyword(keyword, model["name"])
                ],
            },
            "warnings": report["warnings"],
            "snapshot_state": state,
        }
    raise ValueError(f"不支持的输出视图: {detail}")


def query_comfyui_info(
    root: str | Path | None = None,
    cached: bool = False,
    detail: str = "summary",
    keyword: str | None = None,
) -> dict[str, Any]:
    cache_error = None
    state = "refreshed"
    keyword = keyword.strip() if keyword else None
    if keyword is not None and detail != "compact":
        raise ComfyUIInfoError("--keyword 只能与 --compact 一起使用")
    if cached:
        try:
            cached_report = load_snapshot()
            requested_root = root or os.environ.get("COMFYUI_ROOT")
            if requested_root and not _cache_matches_root(
                cached_report, requested_root
            ):
                raise ComfyUIInfoError("快照根目录与本次指定目录不一致")
        except ComfyUIInfoError as error:
            cache_error = error
        else:
            report = cached_report
            state = "reused"
    if state == "refreshed":
        report = collect_comfyui_info(root=root)
        if cache_error and report["comfyui_root"] is not None:
            report["warnings"].append(f"缓存未复用，已重新扫描: {cache_error}")
        if report["comfyui_root"] is not None:
            save_snapshot(report)
    if detail == "full":
        report_path = (
            str(SNAPSHOT_JSON.resolve())
            if report["comfyui_root"] is not None
            else None
        )
        message = (
            f"完整报告已生成并保存在 {report_path}"
            if report_path
            else "未找到 ComfyUI 目录，完整报告未生成"
        )
        return {
            "message": message,
            "path": report_path,
            "generated_at": report["generated_at"],
            "snapshot_state": state,
        }
    return _build_view(report, detail, state, keyword)
