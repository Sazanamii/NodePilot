import argparse
import sys
from typing import Any


class WorkflowError(Exception):
    pass


def run_with_errors(handler: Any, args: argparse.Namespace) -> int:
    try:
        return handler(args)
    except (WorkflowError, OSError) as error:
        print(f"错误: {error}", file=sys.stderr)
        return 2
