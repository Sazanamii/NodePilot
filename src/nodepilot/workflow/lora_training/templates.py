import os
import re
import shlex
import tomllib
from pathlib import Path
from typing import Any


TEMPLATES = ("train_full_1500", "train_test_50", "train_test_50_512",
             "train_test_50_768", "train_test_50_fp8")


FLAGS = set("""
pretrained_model_name_or_path dataset_config output_dir output_name save_model_as
network_module network_dim network_alpha network_train_unet_only learning_rate
optimizer_type lr_scheduler lr_warmup_steps mixed_precision save_precision full_bf16
max_train_steps save_every_n_steps logging_dir cache_latents_to_disk fp8_base_unet
cache_text_encoder_outputs_to_disk tokenizer_cache_dir gradient_checkpointing
mem_eff_attn seed sdpa
""".split())


def _root() -> Path:
    return Path(os.environ.get("COMFYUI_ROOT", r"D:\software\comfyui\ComfyUI")).resolve().parent


def _recipe(template: str) -> dict[str, str | None]:
    if template not in TEMPLATES:
        raise ValueError(f"Unknown template. Choose from {TEMPLATES}")
    path = _root() / "Lora" / (template + ".bat")
    lines = iter(path.read_text(encoding="utf-8-sig").splitlines())
    header = r"venv\Scripts\accelerate.exe launch --num_cpu_threads_per_process 8 sdxl_train_network.py ^"
    if not any(line.strip() == header for line in lines):
        raise ValueError(f"Unsupported launcher in {path}")
    options = {}
    for line in lines:
        line = line.strip()
        parts = shlex.split(line.removesuffix("^"), posix=False)
        if not 1 <= len(parts) <= 2 or not parts[0].startswith("--"):
            raise ValueError(f"Unexpected template line {line}")
        key = parts[0][2:]
        if key not in FLAGS or key in options:
            raise ValueError(f"Unexpected option {key}")
        options[key] = parts[1].strip('"') if len(parts) == 2 else None
        if not line.endswith("^"):
            break
    else:
        raise ValueError("Incomplete training command")
    if options.get("network_module") != "networks.lora" or options.get("save_model_as") != "safetensors":
        raise ValueError("Expected sd-scripts LoRA safetensors recipe")
    return options


def list_lora_templates() -> dict[str, Any]:
    """List local SDXL batch recipes and their actual step counts without training."""
    folder = _root() / "Lora"
    recipes = {}
    for name in TEMPLATES:
        if (folder / (name + ".bat")).is_file():
            opts = _recipe(name)
            recipes[name] = {key: opts[key] for key in
                             ("max_train_steps", "dataset_config", "output_name")}
    return {"directory": str(folder), "templates": recipes}


def training_steps(template: str) -> int:
    """Read the fixed max_train_steps of a local recipe for budget estimation."""
    value = _recipe(template).get("max_train_steps")
    if value is None or not value.isdecimal() or int(value) <= 0:
        raise ValueError(f"Template {template} has no positive max_train_steps")
    return int(value)


def plan_lora_training(template: str, output_name: str) -> dict[str, Any]:
    """规划本地脚本训练 LoRA。Preview a local sd-scripts run. Use a fresh weight basename without extension."""
    if not re.fullmatch(r"[\w-]{1,100}", output_name) or re.fullmatch(
        r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9]", output_name, re.I
    ):
        raise ValueError("Invalid output basename")
    opts = _recipe(template)
    opts["output_name"] = output_name
    cwd = _root() / "sdscripts"
    launcher = cwd / "venv/Scripts/accelerate.exe"
    script = cwd / "sdxl_train_network.py"
    config = Path(opts["dataset_config"])
    for path in (launcher, script, config, Path(opts["pretrained_model_name_or_path"])):
        if not path.is_file():
            raise FileNotFoundError(str(path))
    datasets = tomllib.loads(config.read_text(encoding="utf-8-sig"))["datasets"]
    for dataset in datasets:
        for subset in dataset["subsets"]:
            if not Path(subset["image_dir"]).is_dir():
                raise ValueError(f"Missing image folder {subset['image_dir']}")
    folder = Path(opts["output_dir"])
    output = folder / (output_name + ".safetensors")
    if not folder.is_dir():
        raise FileNotFoundError(str(folder))
    if output.exists() or any(folder.glob(output_name + "-step*.safetensors")):
        raise FileExistsError(f"Choose a new output name for {output}")
    command = [str(launcher), "launch", "--num_cpu_threads_per_process", "8", script.name]
    for key, value in opts.items():
        command.append("--" + key)
        if value is not None:
            command.append(value)
    return {"template": template, "cwd": str(cwd), "command": command,
            "output": str(output), "resolutions": [d.get("resolution") for d in datasets]}
