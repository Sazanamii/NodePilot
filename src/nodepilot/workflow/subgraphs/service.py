from pathlib import Path
from uuid import uuid4

from ..errors import WorkflowError
from ..graph import ordered
from ..workflow_editor import WorkflowDocument, NodeRegistry
from ..workflow_editor.canvas import CONTROL, widget_values
from ..workflow_editor.document import _is_link
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.storage import new_workflow_path, _write_json_atomic


def extract_comfyui_subgraph(workflow_path: str, node_ids: list[str],
                              out_path: str | None = None, include_upstream: bool = False,
                              object_info_path: str | None = None) -> dict:
    """Select nodes or their full upstream closure. Supply out_path to save an editable
    draft fragment. Inputs keyed by original node.field must be bound when inserting."""
    doc = WorkflowDocument.load(workflow_path)
    if not node_ids:
        raise WorkflowError("Select nodes")
    closure = ordered(doc, node_ids)
    keep = set(closure if include_upstream else node_ids)
    incoming, outgoing, ops = {}, {}, []
    for key, n in doc.data.items():
        for field, value in n["inputs"].items():
            if not _is_link(value):
                continue
            src = str(value[0])
            label = f"{key}.{field}"
            if key in keep and src not in keep:
                incoming[label] = value
                ops.append(dict(op="disconnect", node_id=key, field=field))
            elif key not in keep and src in keep:
                outgoing[label] = value
        if key not in keep:
            ops.append(dict(op="remove_node", node_id=key))
    fragment, _, errors = prepare_patch(doc, ops, NodeRegistry.load(object_info_path), draft=True)
    result = dict(status="blocked" if errors else "preview", revision=doc.revision, errors=errors,
                  inputs=incoming, outputs=outgoing, nodes=sorted(keep))
    if not errors and out_path:
        path = new_workflow_path(out_path)
        fragment.canvas.update(id=str(uuid4()), revision=0, groups=[], extra={
            "nodepilot_fragment": dict(inputs=incoming, outputs=outgoing, source_revision=doc.revision)})
        _write_json_atomic(path,fragment.canvas,overwrite=False)
        result.update(status="saved", output_path=str(path))
    return result


def insert_comfyui_subgraph(workflow_path: str, fragment_path: str,
                             bindings: dict[str, list], destinations: dict[str, list],
                             out_path: str | None = None, base_hash: str | None = None,
                             fragment_hash: str | None = None, object_info_path: str | None = None) -> dict:
    """Map fragment input node.field to [targetGraphSourceId,slot] and target
    destination node.field to [fragmentSourceId,slot]. Preview without out_path;
    save with both hashes and a new out_path. Existing links at destinations are replaced."""
    doc = WorkflowDocument.load(workflow_path)
    part = WorkflowDocument.load(fragment_path)
    if out_path and (doc.revision != base_hash or part.revision != fragment_hash):
        raise WorkflowError("Preview again and supply both revisions")
    boundary = part.canvas.get("extra", {}).get("nodepilot_fragment")
    if not boundary or set(bindings) != set(boundary["inputs"]):
        raise WorkflowError("Use an extracted fragment and bind every exposed input")
    if not destinations:
        raise WorkflowError("Specify at least one downstream destination")
    offset = max([doc.canvas.get("last_node_id",0), *map(int,doc.data)])
    ids = {k:str(offset+i) for i,k in enumerate(ordered(part),1)}
    left = max((n["pos"][0]+n["size"][0] for n in doc.nodes().values()),default=0)+150
    origin = min(n["pos"][0] for n in part.nodes().values())
    ops = []
    def link(value, mapping):
        if not _is_link(value) or str(value[0]) not in mapping or value[1] < 0:
            raise WorkflowError(f"Invalid port {value}")
        return [mapping[str(value[0])], value[1]]
    for key,new in ids.items():
        n = part.data[key]
        ui = part.nodes()[key]
        if ui.get("mode",0) != 0:
            raise WorkflowError("Disabled or bypassed fragments are unsupported")
        values = {f:link(v,ids) if _is_link(v) else v for f,v in n["inputs"].items()}
        for label, value in bindings.items():
            owner, _, field = label.partition(".")
            if owner == key:
                values[field] = link(value,{k:k for k in doc.data})
        for owner, field in part.pending():
            if owner == key:
                values.pop(field,None)
        widgets = widget_values(ui)
        if CONTROL in widgets:
            values[CONTROL] = widgets[CONTROL]
        x,y = ui["pos"]
        ops.append(dict(op="add_node",node_id=new,class_type=n["class_type"],values=values,
                        title=ui.get("title") or n["class_type"],pos=[left+x-origin,y]))
    for label, value in destinations.items():
        target, _, field = label.partition(".")
        if target not in doc.data:
            raise WorkflowError(f"Unknown destination {target}")
        source, slot = link(value,ids)
        ops.append(dict(op="connect",node_id=target,field=field,source_id=source,slot=slot))
    candidate, _, errors = prepare_patch(doc,ops,NodeRegistry.load(object_info_path))
    result = dict(status="blocked" if errors else "preview", revision=doc.revision,
                  fragment_hash=part.revision, errors=errors, ids=ids, destinations=destinations)
    if out_path and not errors:
        path = new_workflow_path(out_path)
        candidate.canvas.update(id=str(uuid4()),revision=0)
        _write_json_atomic(path,candidate.canvas,overwrite=False)
        result.update(status="saved", output_path=str(path))
    return result
