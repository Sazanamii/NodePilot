"""Measured device time requires a trusted server-side provider."""

from typing import Protocol

from ..contracts import Outcome


class GpuMeter(Protocol):
    def estimate(self, tool: str, arguments: dict) -> int | None:
        """Upper estimate for this whole invocation, in seconds."""
        ...

    def measured(self, outcome: Outcome) -> float | None:
        """Final device seconds for this complete external job or batch."""
        ...


def execution_duration(status):
    """ComfyUI execution interval in ms. No queue time or GPU attribution."""
    starts, ends = [], []
    for message in status.get("messages", ()):
        if not isinstance(message, (tuple, list)) or len(message) != 2:
            continue
        kind, fields = message
        stamp = fields.get("timestamp") if isinstance(fields, dict) else None
        if type(stamp) is not int:
            continue
        if kind == "execution_start":
            starts.append(stamp)
        elif kind in ("execution_success", "execution_error", "execution_interrupted"):
            ends.append(stamp)
    if len(starts) == len(ends) == 1 and ends[0] >= starts[0]:
        return ends[0] - starts[0]
    return None


def total_duration(data):
    jobs = data.get("jobs")
    if jobs is None:
        jobs = [data]
    durations = [j.get("duration_ms") for j in jobs if isinstance(j, dict)]
    if (
        durations
        and len(jobs) == len(durations)
        and all(type(v) is int and v >= 0 for v in durations)
    ):
        return sum(durations)
    return None
