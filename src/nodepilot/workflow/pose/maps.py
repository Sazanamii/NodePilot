"""Single-person OpenPose control maps. Coordinates are normalized to the canvas."""
import colorsys
import hashlib
import os
import re
from pathlib import Path
from typing import Annotated, Any

# Load native libraries before Windows MCP starts reading stdin.
import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..comfyui_info.scan import find_comfyui_root
from ..errors import WorkflowError

Unit = Annotated[float, Field(ge=0, le=1, strict=True)]
Point = Annotated[list[Unit], Field(min_length=2, max_length=2)]
Hand = Annotated[list[Point], Field(min_length=20, max_length=20)]
EDGES = ((1,2),(1,5),(2,3),(3,4),(5,6),(6,7),(1,8),(8,9),(9,10),
         (1,11),(11,12),(12,13),(1,0),(0,14),(14,16),(0,15),(15,17))


class Pose(BaseModel):
    """One person. [x,y] in 0..1 from top left. Left/right are the subject's."""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    width: int = Field(default=832, ge=256, le=2048, multiple_of=8, strict=True)
    height: int = Field(default=1216, ge=256, le=2048, multiple_of=8, strict=True)
    body: list[Point | None] = Field(min_length=18, max_length=18, description=(
        "COCO18 order: nose, neck, right shoulder/elbow/wrist, left shoulder/elbow/wrist, "
        "right hip/knee/ankle, left hip/knee/ankle, right eye, left eye, right ear, left ear. "
        "Use null for hidden joints. For a front view the subject's right is on screen left."))
    right_hand: Hand | None = Field(None, description="20 points: thumb,index,middle,ring,pinky, four per finger from base to tip. Wrist comes from body.")
    left_hand: Hand | None = Field(None, description="Same order as right_hand.")

    @model_validator(mode="after")
    def connected(self):
        if not any(self.body[i] and self.body[j] and self.body[i] != self.body[j] for i,j in EDGES):
            raise ValueError("Provide at least one visible body segment")
        for wrist, hand in ((4, self.right_hand), (7, self.left_hand)):
            if hand and self.body[wrist] is None:
                raise ValueError("A hand requires its corresponding wrist")
        return self

    @property
    def filename(self):
        key = hashlib.sha256(self.model_dump_json().encode()).hexdigest()[:24]
        return f"nodepilot-pose-v1-{key}.png"


def generated_map(name):
    return isinstance(name, str) and bool(re.fullmatch(r"nodepilot-pose-v1-[a-f0-9]{24}\.png", name))


def input_dir():
    if value := os.getenv("COMFYUI_INPUT_DIR"):
        return Path(value).expanduser().resolve()
    root, _ = find_comfyui_root()
    if not root:
        raise WorkflowError("Set COMFYUI_ROOT or COMFYUI_INPUT_DIR")
    return root / "input"


def render(pose: Pose) -> bytes:
    w, h = pose.width, pose.height
    canvas = np.zeros((h, w, 3), dtype=np.uint8)
    scale = min(w / 832, h / 1216)

    def pixel(p):
        return round(p[0]*(w-1)), round(p[1]*(h-1))

    def color(i, count, brightness=1.0):
        return tuple(int(255*c) for c in colorsys.hsv_to_rgb(i/count, 1, brightness)[::-1])

    for i, (a, b) in enumerate(EDGES):
        if pose.body[a] and pose.body[b]:
            cv2.line(canvas, pixel(pose.body[a]), pixel(pose.body[b]), color(i,18,.65),
                     max(2, round(9*scale)), cv2.LINE_AA)
    for i, point in enumerate(pose.body):
        if point:
            cv2.circle(canvas, pixel(point), max(2, round(6*scale)), color(i,18), -1)
    for wrist, hand in ((4, pose.right_hand), (7, pose.left_hand)):
        for i, point in enumerate(hand or []):
            start = hand[i-1] if i % 4 else pose.body[wrist]
            radius = max(1, round(3*scale))
            cv2.line(canvas, pixel(start), pixel(point), color(i,20), radius, cv2.LINE_AA)
            cv2.circle(canvas, pixel(point), radius, (255,0,0), -1)
    ok, data = cv2.imencode(".png", canvas)
    if not ok:
        raise WorkflowError("Could not encode pose PNG")
    return data.tobytes()


def save_pose(pose: Pose) -> dict[str, Any]:
    folder = input_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / pose.filename
    data = render(pose)
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if path.is_symlink() or path.read_bytes() != data:
            raise WorkflowError(f"Conflicting pose file: {path}")
    return dict(pose_image=path.name, path=str(path), width=pose.width, height=pose.height,
                preprocessor="none", pose=pose.model_dump())
