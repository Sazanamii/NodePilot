"""Dependencies of execution nodes, independent of numeric IDs and UI order."""
from graphlib import TopologicalSorter, CycleError

from .errors import WorkflowError
from .workflow_editor.document import _is_link


def parents(doc):
    return {k: list(dict.fromkeys(str(v[0]) for v in node["inputs"].values() if _is_link(v)))
            for k,node in doc.data.items()}


def ordered(doc, roots=None):
    deps = parents(doc)
    pending = list(deps if roots is None else roots)
    keep = {}
    while pending:
        k = pending.pop()
        if k not in deps:
            raise WorkflowError(f"Missing node {k}")
        if k not in keep:
            keep[k] = deps[k]
            pending.extend(deps[k])
    try:
        return list(TopologicalSorter(keep).static_order())
    except CycleError as exc:
        raise WorkflowError("Workflow contains a cycle") from exc
