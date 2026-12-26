"""Execution checks that must not prevent editing incomplete UI graphs."""

from .document import _is_link

WEIGHTS = {"CheckpointLoaderSimple": "ckpt_name", "VAELoader": "vae_name",
           "UNETLoader": "unet_name", "ControlNetLoader": "control_net_name"}


def graph_health(doc, registry):
    blockers, warnings = [], []
    outputs, unknown = [], []
    loads = {}

    def issue(node_id, field, code, message, **extra):
        return dict(node_id=node_id, field=field, code=code, message=message, **extra)

    nodes = doc.nodes()
    for key, node in doc.data.items():
        kind, values = node["class_type"], node["inputs"]
        if nodes[key].get("mode", 0) != 0:
            blockers.append(issue(key, "mode", "inactive_node", "禁用或旁路节点请在画布执行"))
        if kind == "TrainLoraNode":
            blockers.append(issue(key, "class_type", "training_node", "请使用独立的 start_lora_training"))
        flag = registry.nodes.get(kind, {}).get("output_node")
        if flag is True:
            outputs.append(key)
        elif flag is not False:
            unknown.append(key)
        field = WEIGHTS.get(kind)
        name = values.get(field)
        if field and isinstance(name, str) and name:
            first = loads.setdefault((kind, name), key)
            if first != key:
                warnings.append(issue(key, field, "duplicate_loader", "同一权重已由其他节点加载",
                                      related_node=first))
        latent, denoise = values.get("latent_image"), values.get("denoise")
        if (kind == "KSampler" and _is_link(latent) and type(denoise) in (int, float)
                and denoise < 1 and doc.data.get(str(latent[0]), {}).get("class_type") == "EmptyLatentImage"):
            warnings.append(issue(key, "denoise", "partial_empty_latent", "空潜空间使用了低于 1 的降噪强度，请核对"))

    if not outputs and not unknown and doc.data:
        blockers.append(issue("", "nodes", "no_output", "没有输出节点，请连接保存或预览节点"))
    if unknown:
        warnings.append(issue("", "output_node", "unknown_output_metadata",
                              "部分节点缺少输出标记，跳过分支可达性判断", node_ids=unknown))
    elif outputs:
        seen = set()
        stack = outputs.copy()
        while stack:
            key = stack.pop()
            if key in seen or key not in doc.data:
                continue
            seen.add(key)
            stack.extend(str(v[0]) for v in doc.data[key]["inputs"].values() if _is_link(v))
        for key in sorted(doc.data.keys() - seen):
            warnings.append(issue(key, "outputs", "unused_branch", "该节点未连接到任何输出"))
    return dict(output_nodes=outputs, blockers=blockers, warnings=warnings)
