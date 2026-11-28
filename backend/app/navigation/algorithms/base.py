"""Base classes and utilities for pathfinding algorithms.
All algorithms return a ``PathResult`` dataclass containing the path (list of (row,col) tuples),
the number of explored nodes, the total cost (according to the algorithm's cost model) and the
execution time in milliseconds.
"""

import time
from dataclasses import dataclass
from typing import List, Tuple, Optional


@dataclass
class PathResult:
    """Result wrapper for a path‑finding run.

    Attributes
    ----------
    path: ``list[tuple[int, int]] | None`` – sequence from start to goal inclusive;
          ``None`` indicates no reachable path.
    cost: ``float | None`` – total accumulated cost according to the algorithm's model.
    nodes_explored: ``int`` – how many grid cells were popped/expanded.
    execution_time_ms: ``float`` – wall‑clock time spent in the search.
    """

    path: Optional[List[Tuple[int, int]]]
    cost: Optional[float]
    nodes_explored: int
    execution_time_ms: float

    @property
    def found(self) -> bool:
        return self.path is not None


class SearchAlgorithm:
    """Abstract base class for concrete search algorithms.

    Sub‑classes must implement ``search(self, env, start, goal)`` returning a ``PathResult``.
    ``__call__`` proxies to ``search`` so algorithms can be used like functions.
    """

    name: str = "base"

    def __call__(self, env, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:
        return self.search(env, start, goal)

    def search(self, env, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:  # pragma: no cover
        raise NotImplementedError
