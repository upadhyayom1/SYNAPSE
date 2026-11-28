"""Risk‑aware A* implementation.

The algorithm incorporates the cell ``risk_score`` into the edge cost using a
configurable ``risk_weight`` (>=0).  The total traversal cost for a step is:

    base_distance * terrain_cost + risk_weight * risk_score

Hard safety constraints can be enforced via ``max_cell_risk`` – any cell whose
``risk_score`` exceeds this value is treated as blocked during the search.
"""

import heapq
import time
from math import sqrt
from typing import List, Tuple, Optional

from .base import SearchAlgorithm, PathResult
from ..grid import GridEnvironment, MovementMode


def _heuristic(env: GridEnvironment, a: Tuple[int, int], b: Tuple[int, int]) -> float:
    ar, ac = a
    br, bc = b
    dr = abs(ar - br)
    dc = abs(ac - bc)
    if env.movement == MovementMode.FOUR_DIRECTIONS:
        return dr + dc
    D = 1.0
    D2 = sqrt(2)
    return D * (dr + dc) + (D2 - 2 * D) * min(dr, dc)


class RiskAwareAStar(SearchAlgorithm):
    """A* that adds risk to the cost model.

    Parameters
    ----------
    risk_weight: float, default 1.0 – multiplier for cell ``risk_score``.
    max_cell_risk: Optional[float] – if provided, any cell with ``risk_score``
        greater than this is considered impassable (hard constraint).
    """

    name = "risk_astar"

    def __init__(self, risk_weight: float = 1.0, max_cell_risk: Optional[float] = None):
        if risk_weight < 0:
            raise ValueError("risk_weight must be non‑negative")
        self.risk_weight = risk_weight
        self.max_cell_risk = max_cell_risk

    def _edge_cost(self, env: GridEnvironment, src: Tuple[int, int], dst: Tuple[int, int]) -> float:
        sr, sc = src
        dr, dc = dst
        # geometric distance
        if abs(sr - dr) + abs(sc - dc) == 2:  # diagonal
            base = sqrt(2)
        else:
            base = 1.0
        cell = env.get_cell(dst)
        terrain = cell.terrain_cost
        risk = cell.risk_score
        return base * terrain + self.risk_weight * risk

    def search(self, env: GridEnvironment, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:
        # Apply hard risk constraint by temporarily marking offending cells as blocked
        original_blocked = {}
        if self.max_cell_risk is not None:
            for r in range(env.rows):
                for c in range(env.cols):
                    pt = (r, c)
                    cell = env.get_cell(pt)
                    if not cell.is_blocked and cell.risk_score > self.max_cell_risk:
                        original_blocked[pt] = False
                        cell.is_blocked = True
        start_time = time.time()
        open_set: List[Tuple[float, Tuple[int, int]]] = []
        heapq.heappush(open_set, (0.0, start))
        g_score: dict[Tuple[int, int], float] = {start: 0.0}
        came_from: dict[Tuple[int, int], Optional[Tuple[int, int]]] = {start: None}
        closed: set[Tuple[int, int]] = set()
        nodes_explored = 0

        while open_set:
            _, current = heapq.heappop(open_set)
            if current in closed:
                continue
            closed.add(current)
            nodes_explored += 1
            if current == goal:
                break
            for nb in env.neighbors(current):
                tentative_g = g_score[current] + self._edge_cost(env, current, nb)
                if nb in closed and tentative_g >= g_score.get(nb, float('inf')):
                    continue
                if tentative_g < g_score.get(nb, float('inf')):
                    came_from[nb] = current
                    g_score[nb] = tentative_g
                    f = tentative_g + _heuristic(env, nb, goal)
                    heapq.heappush(open_set, (f, nb))
        else:
            elapsed = (time.time() - start_time) * 1000.0
            # Restore any temporary blocks
            for pt, was_blocked in original_blocked.items():
                env.get_cell(pt).is_blocked = was_blocked
            return PathResult(path=None, cost=None, nodes_explored=nodes_explored, execution_time_ms=elapsed)

        # Reconstruct path
        path: List[Tuple[int, int]] = []
        cur: Optional[Tuple[int, int]] = goal
        while cur is not None:
            path.append(cur)
            cur = came_from[cur]
        path.reverse()
        total_cost = g_score[goal]
        elapsed = (time.time() - start_time) * 1000.0
        # Restore temporary blocks
        for pt, was_blocked in original_blocked.items():
            env.get_cell(pt).is_blocked = was_blocked
        return PathResult(path=path, cost=total_cost, nodes_explored=nodes_explored, execution_time_ms=elapsed)
