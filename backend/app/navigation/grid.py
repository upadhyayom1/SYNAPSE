import math
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Tuple, Optional


class MovementMode(str, Enum):
    """Supported movement configurations for the grid.

    - ``FOUR_DIRECTIONS``: up, down, left, right (default)
    - ``EIGHT_DIRECTIONS``: includes diagonal moves; diagonal moves are only allowed
      when both orthogonal adjacent cells are free (no corner‑cutting).
    """

    FOUR_DIRECTIONS = "four"
    EIGHT_DIRECTIONS = "eight"


@dataclass
class Cell:
    """A single grid cell.

    The defaults correspond to a normal traversable cell.
    ``is_blocked`` marks an impassable obstacle.
    ``terrain_cost``, ``risk_score`` and ``energy_cost`` are non‑negative numbers.
    ``is_dynamic`` indicates a cell that may change during a simulation.
    """

    is_blocked: bool = False
    terrain_cost: float = 1.0
    risk_score: float = 0.0
    energy_cost: float = 1.0
    is_dynamic: bool = False

    def copy(self) -> "Cell":
        """Return a shallow copy of the cell (all attributes are immutable primitives)."""
        return Cell(
            is_blocked=self.is_blocked,
            terrain_cost=self.terrain_cost,
            risk_score=self.risk_score,
            energy_cost=self.energy_cost,
            is_dynamic=self.is_dynamic,
        )


class GridEnvironment:
    """Configurable 2‑D weighted grid.

    The grid stores ``Cell`` objects in a row‑major ``list`` of ``list``.
    Coordinates are ``(row, col)`` using zero‑based indexing.
    ``start`` and ``goal`` are stored separately and must refer to non‑blocked cells.
    ``version`` is incremented whenever the mutable state changes (obstacle add/remove
    or cell property update).  This version can be used by agents to ensure they all
    operate on the same snapshot.
    """

    DEFAULT_DIM = 20
    DEFAULT_MOVEMENT = MovementMode.FOUR_DIRECTIONS

    def __init__(
        self,
        rows: int = DEFAULT_DIM,
        cols: int = DEFAULT_DIM,
        movement: MovementMode = DEFAULT_MOVEMENT,
        start: Optional[Tuple[int, int]] = None,
        goal: Optional[Tuple[int, int]] = None,
    ) -> None:
        """Create a new grid.

        If *start* or *goal* are omitted they default to the top‑left and bottom‑right
        cells of the grid, respectively.  This behaviour adapts to custom dimensions
        (e.g. a 3×3 grid will have goal ``(2, 2)``).
        """
        if rows <= 0 or cols <= 0:
            raise ValueError("Grid dimensions must be positive integers")
        self.rows = rows
        self.cols = cols
        self.movement = movement
        self._grid: List[List[Cell]] = [[Cell() for _ in range(cols)] for _ in range(rows)]
        self._version = 1
        # Resolve defaults based on actual dimensions
        if start is None:
            start = (0, 0)
        if goal is None:
            goal = (rows - 1, cols - 1)
        self.start = start
        self.goal = goal
        self._validate_point(start, "start")
        self._validate_point(goal, "goal")
        # Ensure start/goal are not blocked by default
        self._grid[start[0]][start[1]].is_blocked = False
        self._grid[goal[0]][goal[1]].is_blocked = False
        if rows <= 0 or cols <= 0:
            raise ValueError("Grid dimensions must be positive integers")
        self.rows = rows
        self.cols = cols
        self.movement = movement
        self._grid: List[List[Cell]] = [[Cell() for _ in range(cols)] for _ in range(rows)]
        self._version = 1
        self.start = start
        self.goal = goal
        self._validate_point(start, "start")
        self._validate_point(goal, "goal")
        # Ensure start/goal are not blocked by default
        self._grid[start[0]][start[1]].is_blocked = False
        self._grid[goal[0]][goal[1]].is_blocked = False

    # ---------------------------------------------------------------------
    # Helper validation utilities
    # ---------------------------------------------------------------------
    def _in_bounds(self, point: Tuple[int, int]) -> bool:
        r, c = point
        return 0 <= r < self.rows and 0 <= c < self.cols

    def _validate_point(self, point: Tuple[int, int], name: str) -> None:
        if not self._in_bounds(point):
            raise ValueError(f"{name} coordinate {point} out of bounds for grid {self.rows}x{self.cols}")

    # ---------------------------------------------------------------------
    # Public properties
    # ---------------------------------------------------------------------
    @property
    def version(self) -> int:
        """Current environment version. Incremented on any mutable change."""
        return self._version

    # ---------------------------------------------------------------------
    # Cell accessors & mutators
    # ---------------------------------------------------------------------
    def get_cell(self, point: Tuple[int, int]) -> Cell:
        self._validate_point(point, "cell")
        r, c = point
        return self._grid[r][c]

    def set_cell(self, point: Tuple[int, int], *, is_blocked: Optional[bool] = None,
                 terrain_cost: Optional[float] = None, risk_score: Optional[float] = None,
                 energy_cost: Optional[float] = None, is_dynamic: Optional[bool] = None) -> None:
        """Mutate properties of a cell. Any supplied keyword updates the corresponding field.
        The environment version is incremented if any value actually changes.
        """
        self._validate_point(point, "cell")
        cell = self.get_cell(point)
        changed = False
        if is_blocked is not None and is_blocked != cell.is_blocked:
            cell.is_blocked = is_blocked
            changed = True
        if terrain_cost is not None and terrain_cost != cell.terrain_cost:
            if terrain_cost < 0:
                raise ValueError("terrain_cost must be non‑negative")
            cell.terrain_cost = terrain_cost
            changed = True
        if risk_score is not None and risk_score != cell.risk_score:
            if risk_score < 0:
                raise ValueError("risk_score must be non‑negative")
            cell.risk_score = risk_score
            changed = True
        if energy_cost is not None and energy_cost != cell.energy_cost:
            if energy_cost < 0:
                raise ValueError("energy_cost must be non‑negative")
            cell.energy_cost = energy_cost
            changed = True
        if is_dynamic is not None and is_dynamic != cell.is_dynamic:
            cell.is_dynamic = is_dynamic
            changed = True
        if changed:
            self._version += 1

    # ---------------------------------------------------------------------
    # Obstacle helpers (convenience wrappers)
    # ---------------------------------------------------------------------
    def add_obstacle(self, point: Tuple[int, int]) -> None:
        self.set_cell(point, is_blocked=True)

    def remove_obstacle(self, point: Tuple[int, int]) -> None:
        self.set_cell(point, is_blocked=False)

    # ---------------------------------------------------------------------
    # Start / Goal management
    # ---------------------------------------------------------------------
    def set_start(self, point: Tuple[int, int]) -> None:
        self._validate_point(point, "start")
        if self.get_cell(point).is_blocked:
            raise ValueError("Start position cannot be a blocked cell")
        self.start = point
        self._version += 1

    def set_goal(self, point: Tuple[int, int]) -> None:
        self._validate_point(point, "goal")
        if self.get_cell(point).is_blocked:
            raise ValueError("Goal position cannot be a blocked cell")
        self.goal = point
        self._version += 1

    # ---------------------------------------------------------------------
    # Neighbor generation respecting movement mode and corner‑cutting rules
    # ---------------------------------------------------------------------
    _FOUR_NEIGHBORS = [(-1, 0), (1, 0), (0, -1), (0, 1)]
    _EIGHT_NEIGHBORS = _FOUR_NEIGHBORS + [(-1, -1), (-1, 1), (1, -1), (1, 1)]

    def _can_move_diagonal(self, src: Tuple[int, int], dst: Tuple[int, int]) -> bool:
        """Return ``True`` if diagonal movement from ``src`` to ``dst`` does not cut a corner.
        Corner cutting is prohibited when either orthogonal neighbour sharing a side with
        ``src`` is blocked.
        """
        sr, sc = src
        dr, dc = dst
        # Determine the two orthogonal neighbours that would be crossed
        ortho1 = (sr, dc)
        ortho2 = (dr, sc)
        for ortho in (ortho1, ortho2):
            if not self._in_bounds(ortho):
                continue
            if self.get_cell(ortho).is_blocked:
                return False
        return True

    def neighbors(self, point: Tuple[int, int]) -> List[Tuple[int, int]]:
        """Return a list of reachable neighbour coordinates from ``point``.
        Cells that are blocked are omitted. Diagonal moves are only included for
        ``EIGHT_DIRECTIONS`` when corner‑cutting is not violated.
        """
        self._validate_point(point, "point")
        r, c = point
        deltas = self._FOUR_NEIGHBORS if self.movement == MovementMode.FOUR_DIRECTIONS else self._EIGHT_NEIGHBORS
        neighbours: List[Tuple[int, int]] = []
        for dr, dc in deltas:
            nr, nc = r + dr, c + dc
            if not self._in_bounds((nr, nc)):
                continue
            if self.get_cell((nr, nc)).is_blocked:
                continue
            if abs(dr) == 1 and abs(dc) == 1:  # diagonal
                if self.movement == MovementMode.EIGHT_DIRECTIONS and not self._can_move_diagonal((r, c), (nr, nc)):
                    continue
            neighbours.append((nr, nc))
        return neighbours

    # ---------------------------------------------------------------------
    # Random environment generation
    # ---------------------------------------------------------------------
    def randomize(
        self,
        *,
        obstacle_density: float = 0.1,
        terrain_range: Tuple[float, float] = (1.0, 3.0),
        risk_range: Tuple[float, float] = (0.0, 10.0),
        energy_range: Tuple[float, float] = (1.0, 4.0),
        seed: Optional[int] = None,
        ensure_path: bool = True,
    ) -> None:
        """Populate the grid with random values.

        Parameters
        ----------
        obstacle_density: Fraction of cells that become blocked (0‑1).
        terrain_range, risk_range, energy_range: Inclusive ranges for the respective costs.
        seed: Optional random seed for reproducibility.
        ensure_path: If ``True`` the method will retry until a path exists between the
            current ``start`` and ``goal`` (using a simple BFS check).  This may loop
            indefinitely for extreme densities; the caller should choose a reasonable
            density.
        """
        rnd = random.Random(seed)
        # First clear any existing dynamic data but keep start/goal unblocked
        for r in range(self.rows):
            for c in range(self.cols):
                if (r, c) in (self.start, self.goal):
                    continue
                self._grid[r][c] = Cell()
        # Populate obstacles
        for r in range(self.rows):
            for c in range(self.cols):
                if (r, c) in (self.start, self.goal):
                    continue
                if rnd.random() < obstacle_density:
                    self._grid[r][c].is_blocked = True
        # Populate costs for non‑blocked cells
        for r in range(self.rows):
            for c in range(self.cols):
                cell = self._grid[r][c]
                if cell.is_blocked:
                    continue
                cell.terrain_cost = rnd.uniform(*terrain_range)
                cell.risk_score = rnd.uniform(*risk_range)
                cell.energy_cost = rnd.uniform(*energy_range)
        self._version += 1
        if ensure_path:
            # Simple BFS existence check – we import lazily to avoid circular imports
            from collections import deque

            def bfs_exists() -> bool:
                visited = set()
                q = deque([self.start])
                visited.add(self.start)
                while q:
                    cur = q.popleft()
                    if cur == self.goal:
                        return True
                    for nb in self.neighbors(cur):
                        if nb not in visited:
                            visited.add(nb)
                            q.append(nb)
                return False

            # Retry up to a reasonable bound
            attempts = 0
            max_attempts = 20
            while attempts < max_attempts and not bfs_exists():
                attempts += 1
                # regenerate obstacles only (keep costs)
                for r in range(self.rows):
                    for c in range(self.cols):
                        if (r, c) in (self.start, self.goal):
                            continue
                        self._grid[r][c].is_blocked = rnd.random() < obstacle_density
                self._version += 1
            # If after retries still no path, we leave the grid as‑is; callers can handle

    # ---------------------------------------------------------------------
    # Snapshot / copy utilities (useful for agents to share a stable view)
    # ---------------------------------------------------------------------
    def snapshot(self) -> "GridEnvironment":
        """Return a deep copy of the environment with its current version.
        The copy shares no mutable state with the original.
        """
        import copy
        new_env = GridEnvironment(self.rows, self.cols, self.movement, self.start, self.goal)
        new_env._grid = [[cell.copy() for cell in row] for row in self._grid]
        new_env._version = self._version
        return new_env

    # ---------------------------------------------------------------------
    # Utility display helpers (not required for core logic but handy for debugging)
    # ---------------------------------------------------------------------
    def __repr__(self) -> str:
        return (
            f"GridEnvironment(rows={self.rows}, cols={self.cols}, movement={self.movement}, "
            f"start={self.start}, goal={self.goal}, version={self.version})"
        )
