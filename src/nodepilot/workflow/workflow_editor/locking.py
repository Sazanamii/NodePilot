"""Per-output advisory locks, released by the OS on process exit."""
import hashlib
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from ..errors import WorkflowError


@contextmanager
def workflow_lock(path: Path, timeout=15):
    key = hashlib.sha256(os.fsencode(os.path.normcase(path.resolve()))).hexdigest()
    folder = Path(tempfile.gettempdir()) / "nodepilot-workflow-locks"
    folder.mkdir(mode=0o700, exist_ok=True)
    # Keep the inode stable for processes that are already waiting.
    with (folder / key).open("a+b") as stream:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise WorkflowError(f"Workflow busy: {path}") from exc
                time.sleep(0.025)
        yield
