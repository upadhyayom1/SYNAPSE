"""Dijkstra's algorithm for weighted grid navigation.
Each edge cost is the geometric movement distance multiplied by the
destination cell's ``terrain_cost``.  This respects four‑ or eight‑direction
movement as defined by the environment.
"""

import heapq
import time
from typing import List, Tuple, Optional

from .base import SearchAlgorithm, PathResult
from ..grid import GridEnvironment


class Dijkstra(SearchAlgorithm):
    """Dijkstra's shortest‑path algorithm.

    Returns a :class:`PathResult` where ``cost`` is the accumulated weighted
    distance (movement distance × terrain cost).  ``nodes_explored`` counts the
    number of cells popped from the priority queue.
    """

    name = "dijkstra"

    def _edge_cost(self, env: GridEnvironment, src: Tuple[int, int], dst: Tuple[int, int]) -> float:
        sr, sc = src
        dr, dc = dst
        # geometric distance
        if abs(sr - dr) + abs(sc - dc) == 2:  # diagonal
            base = (2 ** 0.5)
        else:
            base = 1.0
        terrain = env.get_cell(dst).terrain_cost
        return base * terrain

    def search(self, env: GridEnvironment, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:
        start_time = time.time()
        rows, cols = env.rows, env.cols
        dist: dict[Tuple[int, int], float] = {start: 0.0}
        prev: dict[Tuple[int, int], Optional[Tuple[int, int]]] = {start: None}
        pq: List[Tuple[float, Tuple[int, int]]] = [(0.0, start)]
        visited = set()
        nodes_explored = 0

        while pq:
            cur_cost, cur = heapq.heappop(pq)
            if cur in visited:
                continue
            visited.add(cur)
            nodes_explored += 1
            if cur == goal:
                break
            for nb in env.neighbors(cur):
                if nb in visited:
                    continue
                new_cost = cur_cost + self._edge_cost(env, cur, nb)
                if nb not in dist or new_cost < dist[nb]:
                    dist[nb] = new_cost
                    prev[nb] = cur
                    heapq.heappush(pq, (new_cost, nb))
        else:
            elapsed = (time.time() - start_time) * 1000.0
            return PathResult(path=None, cost=None, nodes_explored=nodes_explored, execution_time_ms=elapsed)

        # Reconstruct path
        path: List[Tuple[int, int]] = []
        cur: Optional[Tuple[int, int]] = goal
        while cur is not None:
            path.append(cur)
            cur = prev[cur]
        path.reverse()
        total_cost = dist[goal]
        elapsed = (time.time() - start_time) * 1000.0
        return PathResult(path=path, cost=total_cost, nodes_explored=nodes_explored, execution_time_ms=elapsed)
