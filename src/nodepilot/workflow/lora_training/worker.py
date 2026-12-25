import json
import os
import subprocess
import sys
from pathlib import Path


def _worker(directory: Path, plan: dict) -> None:
    # Keep the exit status available to later CLI and MCP sessions.
    env = dict(os.environ, HTTP_PROXY="http://127.0.0.1:9", HTTPS_PROXY="http://127.0.0.1:9",
               NO_PROXY="*", PYTHONUNBUFFERED="1")
    code = -1
    try:
        code = subprocess.run(plan["command"], cwd=plan["cwd"], env=env).returncode
    finally:
        temp = directory / "exit.tmp"
        temp.write_text(str(code), encoding="ascii")
        temp.replace(directory / "exit")
        (directory.parent / "active.lock").unlink(missing_ok=True)


if __name__ == "__main__":
    _worker(Path(sys.argv[1]), json.loads(sys.argv[2]))
