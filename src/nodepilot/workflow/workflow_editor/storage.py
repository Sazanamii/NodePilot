import json
import os
import tempfile
from pathlib import Path
from typing import Any

from ..errors import WorkflowError


def _read_json(path: Path) -> Any:
    try:
        with path.open(encoding="utf-8") as file:
            return json.load(file)
    except OSError as error:
        raise WorkflowError(f"无法读取 JSON 文件 {path}: {error}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise WorkflowError(f"JSON 文件格式无效 {path}: {error}") from error


def _write_json_atomic(path: Path, data: Any, indent: int | None = 2, *, overwrite: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=indent)
            file.write("\n")
        if overwrite:
            os.replace(temporary_path, path)
        else:
            try:
                os.link(temporary_path, path)
            except FileExistsError as error:
                raise WorkflowError(f"Output already exists: {path}") from error
            temporary_path.unlink()
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
