"""Breadth‑First Search implementation for the navigation engine.
It treats all moves as equal cost (unweighted) and returns the shortest
number of steps from start to goal.  The algorithm does **not** consider
terrain, risk or energy – those are handled by weighted algorithms.
"""

import time
from collections import deque
from typing import List, Tuple, Optional

from .base import SearchAlgorithm, PathResult
from ..grid import GridEnvironment


class BFS(SearchAlgorithm):
    """Breadth‑First Search for unweighted grids.

    Returns a :class:`PathResult` with ``cost`` equal to the number of steps
    (excluding the start cell).  ``nodes_explored`` counts how many cells were
    dequeued from the frontier.
    """

    name = "bfs"

    def search(self, env: GridEnvironment, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:
        start_time = time.time()
        frontier = deque([start])
        came_from: dict[Tuple[int, int], Optional[Tuple[int, int]]] = {start: None}
        nodes_explored = 0

        while frontier:
            current = frontier.popleft()
            nodes_explored += 1
            if current == goal:
                break
            for nb in env.neighbors(current):
                if nb not in came_from:
                    came_from[nb] = current
                    frontier.append(nb)
        else:
            # Goal not reached
            elapsed = (time.time() - start_time) * 1000.0
            return PathResult(path=None, cost=None, nodes_explored=nodes_explored, execution_time_ms=elapsed)

        # Reconstruct path
        path: List[Tuple[int, int]] = []
        cur: Optional[Tuple[int, int]] = goal
        while cur is not None:
            path.append(cur)
            cur = came_from[cur]
        path.reverse()
        cost = len(path) - 1  # number of moves
        elapsed = (time.time() - start_time) * 1000.0
        return PathResult(path=path, cost=cost, nodes_explored=nodes_explored, execution_time_ms=elapsed)
