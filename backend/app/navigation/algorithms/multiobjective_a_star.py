"""Multi‑Objective A* implementation (weighted‑sum).

The algorithm optimises a linear combination of four metrics:

- distance (geometric step length)
- terrain cost
- risk score
- energy cost

The total edge cost is:
    alpha * base_distance + beta * terrain_cost + gamma * risk_score + delta * energy_cost

The heuristic is admissible because it only accounts for the distance term
(alpha * Manhattan/Octile distance). All other components are non‑negative.
"""

import heapq
import time
from math import sqrt
from typing import List, Tuple, Optional

from .base import SearchAlgorithm, PathResult
from ..grid import GridEnvironment, MovementMode


def _heuristic(env: GridEnvironment, a: Tuple[int, int], b: Tuple[int, int], alpha: float) -> float:
    ar, ac = a
    br, bc = b
    dr = abs(ar - br)
    dc = abs(ac - bc)
    if env.movement == MovementMode.FOUR_DIRECTIONS:
        return alpha * (dr + dc)  # Manhattan * alpha
    D = 1.0
    D2 = sqrt(2)
    return alpha * (D * (dr + dc) + (D2 - 2 * D) * min(dr, dc))


class MultiObjectiveAStar(SearchAlgorithm):
    """Weighted‑sum multi‑objective A*.

    Parameters
    ----------
    alpha, beta, gamma, delta: float (default 1.0)
        Weights for distance, terrain, risk and energy respectively.
    """

    name = "multiobj_astar"

    def __init__(self, alpha: float = 1.0, beta: float = 1.0, gamma: float = 1.0, delta: float = 1.0):
        for w in (alpha, beta, gamma, delta):
            if w < 0:
                raise ValueError("All objective weights must be non‑negative")
        self.alpha = alpha
        self.beta = beta
        self.gamma = gamma
        self.delta = delta

    def _edge_cost(self, env: GridEnvironment, src: Tuple[int, int], dst: Tuple[int, int]) -> float:
        sr, sc = src
        dr, dc = dst
        # geometric distance
        if abs(sr - dr) + abs(sc - dc) == 2:  # diagonal move
            base = sqrt(2)
        else:
            base = 1.0
        cell = env.get_cell(dst)
        return (
            self.alpha * base
            + self.beta * cell.terrain_cost
            + self.gamma * cell.risk_score
            + self.delta * cell.energy_cost
        )

    def search(self, env: GridEnvironment, start: Tuple[int, int], goal: Tuple[int, int]) -> PathResult:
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
                    f = tentative_g + _heuristic(env, nb, goal, self.alpha)
                    heapq.heappush(open_set, (f, nb))
        else:
            elapsed = (time.time() - start_time) * 1000.0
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
        return PathResult(path=path, cost=total_cost, nodes_explored=nodes_explored, execution_time_ms=elapsed)
