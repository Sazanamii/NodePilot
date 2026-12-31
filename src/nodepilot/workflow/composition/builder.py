"""按语义角色搭建 SDXL 图，所有节点和连线通过原有 Patch 校验。"""

from pathlib import Path
from typing import Any

from ..workflow_editor.document import WorkflowDocument
from ..workflow_editor.patch import prepare_patch
from ..workflow_editor.registry import NodeRegistry

from ..errors import WorkflowError
from ..pose.maps import Pose, generated_map, save_pose
from ..parameters import load_presets, resolve_sampling
from ..parameters.resolver import sampling_profile
from ...knowledge.registry import lookup
from ..parameters.linework import GUIDE, matches, wants_lines
from ..parameters.lora import local_guide, strengths
from ..workflow_editor import apply_workflow_patch


class Graph:
    def __init__(self):
        self.operations = []
        self.roles = {}
        self.rows = {}

    def add(self, role, kind, column, **inputs):
        node_id = str(len(self.roles) + 1)
        self.roles[role] = node_id
        row = self.rows.get(column, 0)
        self.rows[column] = row + 1
        self.operations.append(dict(op="add_node", node_id=node_id, class_type=kind,
                                    inputs=inputs, pos=[column * 440, row * 490]))
        return [node_id, 0]


def compose_sdxl_workflow(
    workflow_path: str,
    checkpoint: str,
    subject: str,
    negative: str = "",
    scene: str = "",
    background_top: str = "",
    lighting: str = "",
    action: str = "",
    pose_image: str | None = None,
    pose_model: str | None = None,
    lora: str | None = None,
    lora_strength: float | None = None,
    detail: float = 0.0,
    refine_scale: float = 1.0,
    brightness: float = 1.0,
    seed: int | None = None,
    object_info_path: str | None = None,
    presets_path: str | None = None,
    preset: str | None = None,
    agent_params: dict[str, Any] | None = None,
    user_params: dict[str, Any] | None = None,
    refine_preset: str | None = None,
    refine_agent_params: dict[str, Any] | None = None,
    refine_user_params: dict[str, Any] | None = None,
    preview: bool = False,
    pose: Pose | None = None,
    two_pass: bool | None = None,
    upscale_method: str | None = None,
    lora_clip_strength: float | None = None,
    native_refine: bool | None = None,
    linework: bool | None = None,
    width: int | None = None,
    height: int | None = None,
) -> dict[str, Any]:
    """搭建 ComfyUI 动漫或 SDXL 文生图工作流，仅保存 JSON。Build a new SDXL UI graph from a subject and optional independent effects.

    For arbitrary topology use plan_comfyui_workflow with graph instead.
    Use a bare workflow_path such as portrait.json to save in ComfyUI's
    default workflows folder. Only include a directory if explicitly requested.
    For a selected LoRA, omit both strengths to use local tested guidance.
    lora_strength alone sets both channels. Use lora_clip_strength to override CLIP.
    Default to pose keypoints plus pose_model for human gestures. Encode fingers.
    Use pose_image instead of pose only for existing references. Generated skeleton
    maps bypass detection. Use a compatible OpenPose ControlNet filename. Detail
    controls sharpening. background_top confines extra conditioning to the upper
    45% of the scene. refine_scale > 1 adds a second latent pass (up to 2x).
    Animagine Opt defaults to same-size refinement at 1152x1728 without pose or size.
    Set width and height for other compositions. Set refine_scale only for explicit
    enlargement. Avoid nearest-exact 1.5x or 2x with denoise 0.32 (blocked).
    Set width and height together for the initial canvas, or use pose dimensions.
    native_refine=True passes the original latent directly to a second sampler
    at the same resolution. Do not combine with scaling or two_pass=False.
    Omit two_pass for checkpoint defaults. Animagine XL 4.0 Opt defaults to two passes,
    36 steps, CFG 5.5, dpmpp_3m_sde_gpu and sgm_uniform first. Set false for single pass.
    Explicit user_params override the profile. Agent suggestions do not replace it when
    the matching pass uses its default preset. Use the configured scale when
    refine_scale is omitted. Inspect the decoded result before adding local repair.
    Two passes save both the base image and the finished image. The first
    decode is a side branch and the second sampler uses the original latent.
    Set preview=True for in-memory validation only. Omit seed to leave a draft. Never submits a job.
    Sampling defaults come from presets.yaml. Put suggested steps, cfg,
    sampler_name, scheduler and denoise in agent_params. Reserve user_params
    for explicit user requests, which take priority. Use refine_* for pass two.
    """
    if not subject.strip() or not checkpoint.strip():
        raise WorkflowError("请提供主体描述和 SDXL 底模")
    if pose is not None:
        if pose_image:
            raise WorkflowError("Choose pose or pose_image")
        pose = Pose.model_validate(pose)
        pose_image = pose.filename
    if bool(pose_image) != bool(pose_model):
        raise WorkflowError("姿态控制需要同时指定 pose_image 和 pose_model")
    if not 0 <= detail <= 5 or not 0 <= brightness <= 2:
        raise WorkflowError("detail 范围为 0–5，brightness 范围为 0–2")
    config = load_presets(presets_path)
    defaults = config.get("strategy", {}).get("modes", {}).get("two_pass", {})
    profile = sampling_profile(config, checkpoint)
    auto_size = width is None and height is None and pose is None and not pose_image
    if (width is None) != (height is None):
        raise WorkflowError("Provide width and height together")
    if width is not None:
        if any(type(v) is not int or v % 8 or v < 16 for v in (width, height)):
            raise WorkflowError("Canvas dimensions must be multiples of 8 and at least 16")
        if pose and (width, height) != (pose.width, pose.height):
            raise WorkflowError("Canvas dimensions must match the generated pose")
    else:
        width, height = (pose.width, pose.height) if pose else (1024, 1024)
    lines = wants_lines(subject, linework)
    if two_pass is None:
        two_pass = native_refine or profile.get("two_pass", False)
    if native_refine is None:
        native_refine = bool(profile.get("native_refine") and two_pass
                             and refine_scale == 1 and not upscale_method)
    if native_refine and auto_size and matches(checkpoint):
        width, height = lookup(checkpoint)["native_size"]
    if native_refine and (two_pass is False or refine_scale != 1 or upscale_method):
        raise WorkflowError("native_refine requires two passes without upscaling")
    if two_pass and not native_refine and refine_scale == 1:
        refine_scale = profile.get("scale", defaults.get("scale", 1.25))
        if type(refine_scale) not in (float, int) or not 1 < refine_scale <= 2:
            raise WorkflowError("Invalid two_pass.scale")
    if upscale_method and refine_scale == 1:
        raise WorkflowError("upscale_method requires two_pass or refine_scale > 1")
    if not 1 <= refine_scale <= 2:
        raise WorkflowError("refine_scale 范围为 1–2")
    second_pass = native_refine or refine_scale > 1
    if second_pass and refine_preset is None and not profile.get("refine"):
        refine_preset = defaults.get("baseline_preset")
    method = upscale_method or defaults.get("upscale_method", "nearest-exact")
    refinement_profile = "refine"
    if native_refine:
        refinement_profile = "native_refine"
    elif method == "nearest-exact" and refine_scale >= 1.5:
        refinement_profile = "upscale_lines"
    sampling = resolve_sampling(
        config, checkpoint=checkpoint, guided=bool(pose_image), two_pass=second_pass,
        preset=preset, agent_params=agent_params, user_params=user_params,
        refine_preset=refine_preset, refine_agent_params=refine_agent_params,
        refine_user_params=refine_user_params, refinement_profile=refinement_profile,
    )
    if matches(checkpoint):
        sampling["linework"] = dict(
            guide=GUIDE, initial_size=[width, height], enabled=lines,
            mode="native_refine" if native_refine else "upscale" if second_pass else "single",
        )
    graph = Graph()
    add = graph.add
    model = add("checkpoint", "CheckpointLoaderSimple", 0, ckpt_name=checkpoint)
    clip, vae = [model[0], 1], [model[0], 2]
    guide = local_guide(lora, checkpoint) if lora else None
    if lora:
        lora_strength, lora_clip_strength = strengths(
            guide, lora_strength, lora_clip_strength, default=0.8)
        model = add("lora", "LoraLoader", 1, model=model, clip=clip,
                    lora_name=lora, strength_model=lora_strength, strength_clip=lora_clip_strength)
        clip = [model[0], 1]

    text = subject
    column = 0
    for role, prompt in (("action", action), ("scene", scene), ("lighting", lighting)):
        if prompt.strip():
            text = add(role, "StringConcatenate", column, string_a=text,
                       string_b=prompt, delimiter=", ")
            column += 1
    column = max(column, 2 if lora else 1)
    positive = add("positive", "CLIPTextEncode", column, clip=clip, text=text)
    negative_cond = add("negative", "CLIPTextEncode", column, clip=clip, text=negative)
    latent = add("latent", "EmptyLatentImage", column, width=width, height=height, batch_size=1)
    column += 1
    if background_top.strip():
        background = add("background", "CLIPTextEncode", column - 1,
                         clip=clip, text=background_top)
        region = add("background_area", "ConditioningSetAreaPercentage", column,
                     conditioning=background, x=0.0, y=0.0, width=1.0, height=0.45, strength=0.8)
        positive = add("scene_combine", "ConditioningCombine", column + 1,
                       conditioning_1=positive, conditioning_2=region)
        column += 2
    refine_positive, refine_negative = positive, negative_cond
    if pose_image:
        image = add("pose_image", "LoadImage", 0, image=pose_image)
        pose_guide = image if generated_map(pose_image) else add("pose", "OpenposePreprocessor", 1, image=image)
        control = add("controlnet", "ControlNetLoader", 0, control_net_name=pose_model)
        positive = add("pose_control", "ControlNetApplyAdvanced", column,
                       positive=positive, negative=negative_cond, control_net=control,
                       image=pose_guide, strength=0.8, start_percent=0.0, end_percent=1.0)
        negative_cond = [positive[0], 1]
        column += 1
    samples = add("sampler", "KSampler", column, model=model, positive=positive,
                  negative=negative_cond, latent_image=latent, **sampling["sampler"]["values"])
    if second_pass:
        first_image = add("base_decode", "VAEDecode", column + 1, samples=samples, vae=vae)
        add("base_output", "SaveImage", column + 2, images=first_image,
            filename_prefix="NodePilot/stage1")
    scaled = samples
    if refine_scale > 1:
        scaled = add("upscale", "LatentUpscaleBy", column + 1, samples=samples,
                     upscale_method=method,
                     scale_by=refine_scale)
        sampling["upscale"] = dict(upscale_method=method, scale_by=refine_scale)
        column += 2
    if native_refine:
        column += 1
    if second_pass:
        samples = add("refine", "KSampler", column, model=model, positive=refine_positive,
                      negative=refine_negative, latent_image=scaled, **sampling["refine"]["values"])
    image = add("decode", "VAEDecode", column + 1, samples=samples, vae=vae)
    column += 2
    if brightness != 1.0:
        image = add("brightness", "AdjustBrightness", column, images=image, factor=brightness)
        column += 1
    if detail:
        image = add("detail", "ImageSharpen", column, image=image, alpha=detail)
        column += 1
    add("output", "SaveImage", column, images=image,
        filename_prefix="NodePilot/stage2" if second_pass else "NodePilot")
    if seed is not None:
        graph.operations.append(dict(op="set_seeds", seed=seed))
    if preview:
        registry = NodeRegistry.load(object_info_path, False)
        nodes = [dict(role=role, node_id=op["node_id"], class_type=op["class_type"])
                 for role, op in zip(graph.roles, graph.operations)]
        missing = sorted({n["class_type"] for n in nodes} - registry.nodes.keys())
        result = dict(nodes=nodes, missing_nodes=missing, sampling=sampling,
                      roles=graph.roles, output_path=None, success=False)
        if guide:
            result["lora_guide"] = guide
        if missing:
            return result
        if pose:
            registry.include_input_image(pose.filename)
            result["pose_image"] = pose.filename
        candidate, _, errors = prepare_patch(WorkflowDocument(Path(workflow_path), {}),
                                             graph.operations, registry, draft=seed is None)
        result.update(success=not errors, pending_seeds=candidate.pending(), errors=errors)
        return result
    if pose:
        save_pose(pose)
    result = apply_workflow_patch(workflow_path, graph.operations, create=True, layout_roles=graph.roles,
                                  draft=seed is None, object_info_path=object_info_path)
    if pose:
        result["pose_image"] = pose_image
    if guide:
        result["lora_guide"] = guide
    result["roles"] = graph.roles
    result["sampling"] = sampling
    return result
