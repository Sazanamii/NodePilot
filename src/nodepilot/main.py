import argparse
import sys

from .workflow import WORKFLOWS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nodepilot",
        description="本地 ComfyUI 自动化功能入口",
    )
    subparsers = parser.add_subparsers(
        dest="feature",
        required=True,
        metavar="FEATURE",
    )
    for workflow in WORKFLOWS:
        workflow.register(subparsers)
    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    return args.handler(args)
