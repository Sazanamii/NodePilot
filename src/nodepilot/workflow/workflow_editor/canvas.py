"""ComfyUI 0.4 canvas nodes. Preserve existing widget order, metadata and layout."""
from math import isfinite
from uuid import uuid4

from ..errors import WorkflowError

SEEDS = ("seed", "noise_seed")
CONTROL = "control_after_generate"
PENDING = "nodepilot_pending_seeds"


def empty_canvas():
    return dict(id=str(uuid4()), revision=0, last_node_id=0, last_link_id=0,
                nodes=[], links=[], groups=[], config={}, extra={}, version=0.4)


def widget_names(node):
    named = node.get("widgets_values_named", {})
    if named:
        return list(named)
    names = []
    for port in node.get("inputs", []):
        if port.get("widget"):
            name = port["name"]
            names.append(name)
            if name in SEEDS and len(node.get("widgets_values", [])) > len(names):
                if node["widgets_values"][len(names)] in ("fixed", "randomize", "increment", "decrement"):
                    names.append(CONTROL)
    return names


def widget_values(node):
    values = node.get("widgets_values", [])
    if not isinstance(values, list):
        raise WorkflowError(f"节点 {node['id']} 的自定义控件格式不支持")
    return {**dict(zip(widget_names(node), values)), **node.get("widgets_values_named", {})}


def update_widgets(node, updates):
    values = node.setdefault("widgets_values", [])
    names = widget_names(node)
    for key, value in updates.items():
        if key not in names or names.index(key) >= len(values):
            raise WorkflowError(f"节点 {node['id']} 无法定位控件 {key}")
        values[names.index(key)] = value
        if "widgets_values_named" in node:
            node["widgets_values_named"][key] = value


def position(nodes, requested, size):
    if requested is not None:
        if not (isinstance(requested, list) and len(requested) == 2 and
                all(type(x) in (float, int) and isfinite(x) for x in requested)):
            raise WorkflowError("pos 必须是两个有限数字")
        return requested
    for index in range(len(nodes) * 100 + 100):
        x, y = (index % 4) * 440, (index // 4) * 480
        if all(x + size[0] + 50 <= n["pos"][0] or y + size[1] + 80 <= n["pos"][1]
               or n["pos"][0] + n["size"][0] + 50 <= x
               or n["pos"][1] + n["size"][1] + 80 <= y for n in nodes):
            return [x, y]
    raise WorkflowError("请手动提供 pos")


def make_node(canvas, node_id, kind, schema, inputs, pos):
    sockets, widgets, values, pending = [], [], {}, []
    for group in ("required", "optional"):
        specs = schema.get("input", {}).get(group, {})
        for name in schema.get("input_order", {}).get(group, specs):
            spec = specs[name]
            options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            dtype = "COMBO" if isinstance(spec[0], list) else spec[0]
            port = dict(name=name, type=dtype, link=None)
            if dtype not in ("INT", "FLOAT", "BOOLEAN", "STRING", "COMBO") or options.get("forceInput"):
                sockets.append(port)
                continue
            port["widget"] = {"name": name}
            widgets.append(port)
            choices = spec[0] if isinstance(spec[0], list) else options.get("options", [])
            default = {"INT": 0, "FLOAT": 0.0, "STRING": "", "BOOLEAN": False}.get(dtype)
            if choices:
                default = choices[0]
            elif dtype in ("INT", "FLOAT"):
                default = max(default, options.get("min", default))
            values[name] = options.get("default", default)
            if name in SEEDS and dtype == "INT":
                if inputs.get(name) is None:
                    pending.append(name)
                    inputs.pop(name, None)
                values[name] = 0
                if options.get(CONTROL, True):
                    values[CONTROL] = "fixed"
            elif options.get(CONTROL):
                values[CONTROL] = "fixed"
            inputs.setdefault(name, values[name])
    names = schema.get("output_name", [])
    outputs = [dict(name=names[i] if i < len(names) else dtype, type=dtype, links=[])
               for i, dtype in enumerate(schema.get("output", []))]
    size = [350, max(120, 90 + 26 * (len(values) + max(len(sockets), len(outputs))),
                     260 if kind in ("CLIPTextEncode", "PreviewImage", "SaveImage") else 0)]
    properties = {"Node name for S&R": kind}
    if pending:
        properties[PENDING] = pending
    node = dict(id=int(node_id), type=kind, pos=position(canvas["nodes"], pos, size),
                size=size, flags={}, order=len(canvas["nodes"]), mode=0,
                inputs=sockets + widgets, outputs=outputs, properties=properties,
                widgets_values=list(values.values()), widgets_values_named=values)
    canvas["nodes"].append(node)
    canvas["last_node_id"] = max(canvas.get("last_node_id", 0), *(n["id"] for n in canvas["nodes"]))
    return node


def read_canvas(canvas):
    if not isinstance(canvas, dict) or canvas.get("version") != 0.4 or not all(
        isinstance(canvas.get(key), list) for key in ("nodes", "links")
    ):
        raise WorkflowError("仅支持 ComfyUI UI 0.4 画布 JSON（nodes 和 links 数组）")
    data, links, used = {}, {}, set()
    for link in canvas["links"]:
        if not isinstance(link, list) or len(link) != 6 or link[0] in links:
            raise WorkflowError("画布连线格式错误或 ID 重复")
        links[link[0]] = link
    for node in canvas["nodes"]:
        key = str(node["id"])
        if type(node["id"]) is not int or key in data:
            raise WorkflowError(f"节点 ID 无效或重复 {key}")
        params = widget_values(node)
        params.pop(CONTROL, None)
        if node["type"] == "LoadImage":
            params.pop("upload", None)
        for slot, port in enumerate(node.get("inputs", [])):
            link_id = port.get("link")
            if link_id is None:
                continue
            link = links.get(link_id)
            if not link or link[3:5] != [node["id"], slot]:
                raise WorkflowError(f"节点 {key} 输入 {port['name']} 连线不一致")
            params[port["name"]] = [str(link[1]), link[2]]
            used.add(link_id)
        data[key] = {"class_type": node["type"], "inputs": params}
    if used != set(links):
        raise WorkflowError("画布包含悬空连线")
    return data
