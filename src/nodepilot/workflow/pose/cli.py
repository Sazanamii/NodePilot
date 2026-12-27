import json
from pathlib import Path
from pydantic import ValidationError

from ..errors import WorkflowError, run_with_errors
from .maps import Pose, save_pose


def _run(args):
    try:
        pose = Pose.model_validate_json(Path(args.spec).read_text(encoding="utf-8-sig"))
    except ValidationError as exc:
        raise WorkflowError(str(exc)) from exc
    print(json.dumps(save_pose(pose), ensure_ascii=False))
    return 0


def register(subparsers):
    parser = subparsers.add_parser("pose-map", help="Draw OpenPose keypoints into ComfyUI input")
    parser.add_argument("--spec", required=True)
    parser.set_defaults(handler=lambda args: run_with_errors(_run, args))
