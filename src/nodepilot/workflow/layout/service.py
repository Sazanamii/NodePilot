from uuid import uuid4

from ..errors import WorkflowError
from ..graph import ordered, parents
from ..workflow_editor import WorkflowDocument
from ..workflow_editor.storage import new_workflow_path, _write_json_atomic

LABELS = {
    "CheckpointLoaderSimple": "\u57fa\u7840\u6a21\u578b",
    "ControlNetLoader": "\u63a7\u5236\u6a21\u578b",
    "ControlNetApplyAdvanced": "\u59ff\u6001\u63a7\u5236",
    "EmptyLatentImage": "\u753b\u9762\u5c3a\u5bf8",
    "KSampler": "\u91c7\u6837",
    "VAEDecode": "\u56fe\u50cf\u89e3\u7801",
    "SaveImage": "\u4fdd\u5b58\u56fe\u7247",
    "LatentUpscaleBy": "\u6f5c\u7a7a\u95f4\u653e\u5927",
}
COLORS = ["#356b82","#645698","#327665","#966339","#8c4964"]


def arrange(doc, roles=None):
    nodes, deps = doc.nodes(), parents(doc)
    titles = {v:k for k,v in (roles or {}).items()}
    levels, columns = {}, {}
    for key in ordered(doc):
        depth = max((levels[p]+1 for p in deps[key]), default=0)
        levels[key] = depth
        columns.setdefault(depth, []).append(key)
    groups = []
    order = {k:i for i,k in enumerate(doc.data)}
    x = 0
    for depth, keys in sorted(columns.items()):
        keys.sort(key=order.get)
        width = max(max(340, nodes[k]["size"][0]) for k in keys)
        y = 0
        labels = []
        for k in keys:
            n = nodes[k]
            label = LABELS.get(n["type"], n["type"])
            label = {"positive":"\u6b63\u5411\u63d0\u793a\u8bcd", "negative":"\u8d1f\u5411\u63d0\u793a\u8bcd",
                     "sampler":"\u57fa\u7840\u91c7\u6837", "refine":"\u9ad8\u6e05\u7ec6\u5316",
                     "base_decode": "首轮解码", "base_output": "保存首轮图",
                     "output": "保存成图"}.get(titles.get(k),label)
            n.setdefault("title", label)
            n["pos"] = [x,y]
            labels.append(n["title"] or label)
            y += max(n["size"][1], 400 if n["type"] in ("SaveImage","LoadImage","PreviewImage") else 150) + 95
        groups.append(dict(id=depth+1, title=f"{depth+1:02}  " + " / ".join(labels)[:30],
                           bounding=[x-30,-100,width+60,y-60], color=COLORS[depth%len(COLORS)],
                           font_size=21, flags={}))
        x += width + 155
    doc.canvas["groups"] = groups


def layout_comfyui_workflow(workflow_path: str, out_path: str, apply: bool = False,
                            base_hash: str | None = None) -> dict:
    """Preview dependency columns and color groups. Apply creates a new UI copy,
    replacing positions and groups in that copy only. Existing titles are retained."""
    doc = WorkflowDocument.load(workflow_path)
    revision = doc.revision
    if (apply or base_hash is not None) and base_hash != revision:
        raise WorkflowError("Preview first and supply base_hash")
    arrange(doc)
    result = dict(status="preview", revision=revision, groups=doc.canvas["groups"],
                  positions={k:n["pos"] for k,n in doc.nodes().items()})
    if apply:
        path = new_workflow_path(out_path)
        doc.canvas.update(id=str(uuid4()),revision=0)
        _write_json_atomic(path, doc.canvas, overwrite=False)
        result.update(status="saved", output_path=str(path), output_revision=doc.revision)
    return result
