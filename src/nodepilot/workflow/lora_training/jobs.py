import json
import re
import subprocess
import sys
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import uuid4

from ...runtime.execution.guard import before_submit
from .templates import plan_lora_training


JOBS = Path(".nodepilot/lora-jobs")


def start_lora_training(template: str, output_name: str) -> dict[str, Any]:
    """Launch a GPU training job via local Accelerate and sd-scripts. Never submit to ComfyUI."""
    JOBS.mkdir(parents=True, exist_ok=True)
    lock = JOBS / "active.lock"
    job_id = uuid4().hex
    directory = (JOBS / job_id).resolve()
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        raise ValueError(f"Training lock exists. Check {lock.resolve()}") from None
    try:
        lock.write_text(job_id, encoding="ascii")
        plan = plan_lora_training(template, output_name)
        directory.mkdir()
        (directory / "plan.json").write_text(json.dumps(plan), encoding="utf8")
        with (directory / "train.log").open("wb") as log:
            command = plan["command"]
            before_submit("training", job_id=job_id,
                          steps=int(command[command.index("--max_train_steps") + 1])
                          if "--max_train_steps" in command else None)
            process = subprocess.Popen(
                [sys.executable, str(Path(__file__).with_name("worker.py")), str(directory), json.dumps(plan)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except Exception:
        lock.unlink(missing_ok=True)
        raise
    Thread(target=process.wait, daemon=True).start()
    return {"job_id": job_id, "pid": process.pid, "output": plan["output"],
            "log": str(directory / "train.log")}


def get_lora_job(job_id: str) -> dict[str, Any]:
    """Read the training exit status and recent log, including after an MCP restart."""
    if not re.fullmatch("[0-9a-f]{32}", job_id):
        raise ValueError("Invalid training job ID")
    directory = JOBS / job_id
    plan = json.loads((directory / "plan.json").read_text(encoding="utf8"))
    status = directory / "exit"
    code = int(status.read_text()) if status.exists() else None
    state = "running"
    if code is not None:
        state = "success" if code == 0 and Path(plan["output"]).is_file() else "error"
    with (directory / "train.log").open("rb") as log:
        log.seek(max(0, log.seek(0, 2) - 4096))
        tail = log.read().decode("utf8", errors="replace")
    return {"job_id": job_id, "state": state, "exit_code": code,
            "output": plan["output"], "log_tail": tail}
