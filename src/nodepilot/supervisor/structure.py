"""Derive structural repair choices from installed nodes and live ports."""

from ..workflow.errors import WorkflowError
from ..workflow.connections.port_matcher import _outputs


def node_options(doc, registry, gaps):
    schema = registry.nodes.get("VAEDecode", {})
    inputs = schema.get("input", {}).get("required", {})
    if (set(inputs) != {"samples", "vae"} or inputs["samples"][0] != "LATENT"
            or inputs["vae"][0] != "VAE" or schema.get("output", [])[:1] != ["IMAGE"]):
        return []
    outputs = list(_outputs(doc.nodes(), registry))
    samples = [p for p in outputs if p["type"] == "LATENT"
               and p["class_type"] in {"KSampler", "KSamplerAdvanced"}]
    vaes = [p for p in outputs if p["type"] == "VAE"]
    options = []
    for gap in gaps:
        if gap["reason"] != "no_candidate" or gap["expected"] != "IMAGE":
            continue
        for latent in samples:
            for vae in vaes:
                choice = dict(action="add_decode", node_id=gap["node_id"], field=gap["field"],
                              samples=[latent["source_id"], latent["slot"]],
                              vae=[vae["source_id"], vae["slot"]])
                options.append(dict(choice=choice, target=gap["class_type"],
                                    source=latent["class_type"], decoder="VAEDecode",
                                    vae_source=vae["class_type"]))
    return options


def removal_options(doc, gaps):
    """Only disconnected processing nodes with missing inputs can be discarded."""
    connected = {str(edge[i]) for edge in doc.canvas["links"] for i in (1, 3)}
    eligible = {"VAEDecode", "VAEEncode", "ImageSharpen"}
    missing = {}
    for gap in gaps:
        key = gap["node_id"]
        if key not in connected and gap["class_type"] in eligible:
            missing.setdefault(key, []).append(gap["field"])
    return [
        dict(choice=dict(action="remove_isolated", node_id=key),
             target=doc.data[key]["class_type"], missing=fields)
        for key, fields in missing.items() if len(doc.data) > 1
    ]


def node_operations(doc, options, choices):
    next_id = max(doc.canvas.get("last_node_id", 0), max(map(int, doc.data), default=0)) + 1
    targets = set()
    operations = []
    for choice in choices:
        if not any(choice == item["choice"] for item in options):
            raise WorkflowError("Unavailable structural repair")
        target = choice["node_id"], choice.get("field")
        if target in targets:
            raise WorkflowError("Duplicate structural repair")
        targets.add(target)
        if choice["action"] == "remove_isolated":
            operations.append(dict(op="remove_node", node_id=target[0]))
            continue
        if any(type(choice[k][1]) is not int for k in ("samples", "vae")):
            raise WorkflowError("Invalid output slot")
        key = str(next_id)
        next_id += 1
        operations.append(dict(op="add_node", node_id=key, class_type="VAEDecode",
                               inputs=dict(samples=choice["samples"], vae=choice["vae"])))
        operations.append(dict(op="connect", node_id=target[0], field=target[1],
                               source_id=key, slot=0))
    return operations
