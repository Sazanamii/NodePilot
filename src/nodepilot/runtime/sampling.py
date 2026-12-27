"""ReviewSampler interface. See docs/runtime.md for ownership and acceptance criteria."""

import os
from typing import Protocol

from .config import SamplingSettings
from .contracts import Task


class ReviewSampler(Protocol):
    def pilot_rounds(self, task: Task, batch_size: int) -> int: ...

    def select(self, task: Task, candidates: list[dict], remaining_reviews: int) -> list[str]: ...


class ReviewPlan:
    def __init__(self, settings: SamplingSettings, *, vision_enabled: bool):
        self.settings = settings
        self.vision_enabled = vision_enabled

    def pilot_rounds(self, task: Task, batch_size: int) -> int:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not self.vision_enabled or not self.settings.max_sample_images:
            return 0
        count = min(task.requested_images, self.settings.pilot_images)
        return (count + batch_size - 1) // batch_size

    def select(self, task: Task, candidates: list[dict], remaining_reviews: int) -> list[str]:
        limit = min(remaining_reviews, self.settings.max_sample_images)
        if not self.vision_enabled or limit <= 0:
            return []
        paths, hashes = set(), set()
        abnormal, normal = [], []

        def flagged(row):
            return bool(row.get("warnings") or row.get("valid") is False)

        for row in sorted(candidates, key=flagged, reverse=True):
            if not row.get("path") or row.get("role", "output") != "output":
                continue
            if any(w.get("code") == "unreadable_image" for w in row.get("warnings", [])):
                continue
            path = os.path.normcase(os.path.normpath(row["path"]))
            digest = row.get("sha256") or row.get("content_hash")
            if path in paths or (digest and digest in hashes):
                continue
            paths.add(path)
            if digest:
                hashes.add(digest)
            (abnormal if flagged(row) else normal).append(row["path"])
        count = min(limit - len(abnormal), len(normal))
        if count <= 0:
            return abnormal[:limit]
        # Sample evenly across the run without opening images or using randomness.
        return abnormal + [normal[(2 * i + 1) * len(normal) // (2 * count)] for i in range(count)]
