"""Map validated edits back to the same canvas, keeping unchanged link IDs."""
from ..errors import WorkflowError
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
    old = {tuple(link[1:5]): link for link in canvas["links"]}
    counter = max([canvas.get("last_link_id", 0)] + [link[0] for link in old.values()])
    links = []
    for node in nodes.values():
        for output in node.get("outputs", []):
            output["links"] = []
    for key, node in nodes.items():
        params = document.data[key]["inputs"]
        widgets = widget_values(node)
        updates = {}
        for name, value in params.items():
            if not _is_link(value) and widgets.get(name) != value:
                updates[name] = value
        update_widgets(node, updates)
        ports = {port["name"]: i for i, port in enumerate(node.get("inputs", []))}
        for port in node.get("inputs", []):
            port["link"] = None
        for name, value in params.items():
            if not _is_link(value):
                continue
            source, slot = value
            upstream = nodes[str(source)]
            if name not in ports or slot >= len(upstream.get("outputs", [])):
                raise WorkflowError(f"节点 {key} 的 {name} 缺少对应的画布端口")
            target = ports[name]
            output = upstream["outputs"][slot]
            endpoints = (upstream["id"], slot, node["id"], target)
            link = old.get(endpoints)
            if link is None:
                counter += 1
                link = [counter, *endpoints, output["type"]]
            node["inputs"][target]["link"] = link[0]
            output["links"].append(link[0])
            links.append(link)
    canvas["links"] = sorted(links, key=lambda row: row[0])
    canvas["last_link_id"] = counter
    canvas["revision"] = canvas.get("revision", 0) + 1
