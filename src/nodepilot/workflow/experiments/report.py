from html import escape
from pathlib import Path
from uuid import uuid4

from ..batch_generation.tracking import ROOT, get_comfyui_batch_status
from ..errors import WorkflowError
from ..image_quality.analysis import inspect_image, load_image


def output_path(root, file):
    folder = Path(root).expanduser().resolve()
    path = (folder / file.get("subfolder", "") / file["filename"]).resolve()
    if not path.is_relative_to(folder) or file.get("type") != "output":
        raise WorkflowError("Expected a saved image inside output_dir")
    return path


def compare_comfyui_batch(batch_id: str, output_dir: str, update: bool = True) -> dict:
    """Build a local HTML comparison grid with parameter values, timings and quality metrics."""
    batch = get_comfyui_batch_status(batch_id, update)
    rows, cards = [], []
    for index, job in enumerate(batch["jobs"], 1):
        for node, output in job.get("outputs", {}).items():
            for file in output.get("images", []):
                if file.get("type") != "output":
                    continue
                path = output_path(output_dir, file)
                params = job.get("params", job.get("seeds",{}))
                try:
                    result = inspect_image(load_image(str(path)))
                except WorkflowError as exc:
                    rows.append(dict(index=index, error=str(exc), path=str(path)))
                    continue
                metrics = result["metrics"]
                compact = {k:metrics.get(k) for k in ("laplacian_variance","gradient_ratio_xy","high_pass_energy")}
                rows.append(dict(index=index, node_id=node, image_path=str(path), params=params,
                                 duration_ms=job.get("duration_ms"), metrics=compact, warnings=result["warnings"],
                                 workflow_path=job.get("workflow_path")))
                url = escape(path.as_uri())
                cards.append(f'<article><a href="{url}"><img loading="lazy" src="{url}"></a>'
                             f'<b>#{index} / {escape(node)}</b> {escape(str(params))}'
                             f'<p>{escape(str(compact))}</p><small>{job.get("duration_ms")} ms</small></article>')
    report = None
    if cards:
        report = (ROOT / batch["batch_id"] / (uuid4().hex + ".html")).resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text('<meta charset="utf-8"><title>NodePilot</title><style>body{background:#16212b;'
                          'color:#edf5fb;font:16px system-ui;display:grid;gap:20px;grid-template-columns:'
                          'repeat(auto-fit,minmax(320px,1fr))}article{padding:16px;background:#223545;'
                          'overflow-wrap:anywhere}img{width:100%;display:block;margin-bottom:12px}'
                          'p{color:#9adbc9}</style>' + ''.join(cards), encoding="utf8")
    return dict(counts=batch["counts"], rows=rows, report_path=str(report) if report else None)
