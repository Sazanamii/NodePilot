"""Map validated edits back to the same canvas, keeping unchanged link IDs."""
from ..connections import sync_connections
from .canvas import CONTROL, PENDING, update_widgets, widget_values
from .document import _is_link


def set_seed(node, name, value):
    props = node.setdefault("properties", {})
    if name in props.get(PENDING, []):
        props[PENDING].remove(name)
        if not props[PENDING]:
            del props[PENDING]
    updates = {name: value}
    if CONTROL in widget_values(node):
        updates[CONTROL] = "fixed"
    update_widgets(node, updates)


def sync_canvas(document):
    canvas, nodes = document.canvas, document.nodes()
    for key, node in nodes.items():
        params = document.data[key]["inputs"]
        widgets = widget_values(node)
        updates = {}
        for name, value in params.items():
            if not _is_link(value) and widgets.get(name) != value:
                updates[name] = value
        update_widgets(node, updates)
    sync_connections(document)
    canvas["revision"] = canvas.get("revision", 0) + 1
