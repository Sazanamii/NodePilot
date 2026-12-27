"""ReviewSampler interface. See docs/runtime.md for ownership and acceptance criteria."""
from typing import Protocol

from .contracts import Task


class ReviewSampler(Protocol):
    def pilot_rounds(self, task: Task, batch_size: int) -> int: ...

    def select(self, task: Task, candidates: list[dict], remaining_reviews: int) -> list[str]: ...
