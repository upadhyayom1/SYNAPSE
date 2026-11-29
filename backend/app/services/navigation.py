"""Convert frozen API grids to the existing navigation engine."""

import asyncio

from anyio import CapacityLimiter, to_thread
from pydantic import Field, model_validator

from app.agents.navigation_adapter import GridNavigationPortAdapter
from app.navigation.grid import GridEnvironment
from app.navigation.grid import MovementMode as GridMovement
from app.schemas.common import GridPoint, MovementMode, RoboBaseModel
from app.schemas.navigation import MissionConstraints

_cpu_slots = CapacityLimiter(4)


class CellEdit(RoboBaseModel):
    point: GridPoint
    blocked: bool = False
    terrain_cost: float = Field(default=1, gt=0, le=100)
    risk_score: float = Field(default=0, ge=0, le=100)
    energy_cost: float = Field(default=1, gt=0, le=100)


class GridConfig(RoboBaseModel):
    rows: int = Field(ge=1, le=60)
    cols: int = Field(ge=1, le=60)
    start: GridPoint
    goal: GridPoint
    movement_mode: MovementMode = MovementMode.FOUR
    cell_size_m: float = Field(default=1, gt=0, le=100)
    cells: list[CellEdit] = Field(default_factory=list, max_length=3600)

    @model_validator(mode="after")
    def check_cells(self):
        positions = [cell.point.as_tuple() for cell in self.cells]
        for row, col in [self.start.as_tuple(), self.goal.as_tuple(), *positions]:
            if row >= self.rows or col >= self.cols:
                raise ValueError("Coordinates must be inside the grid.")
        if len(set(positions)) != len(positions):
            raise ValueError("Each cell may have only one edit.")
        if any(c.blocked and c.point in (self.start, self.goal) for c in self.cells):
            raise ValueError("Start and goal must be traversable.")
        return self


class OffloadedNavigation(GridNavigationPortAdapter):
    """The current adapter runs synchronous search inside an async method."""

    async def generate(self, request):
        operation = super().generate
        return await to_thread.run_sync(lambda: asyncio.run(operation(request)), limiter=_cpu_slots)

    async def evaluate(self, request):
        operation = super().evaluate
        return await to_thread.run_sync(lambda: asyncio.run(operation(request)), limiter=_cpu_slots)


def freeze_navigation(grid: GridConfig, environment_id: str, mission: MissionConstraints):
    if mission.allowed_movement != grid.movement_mode:
        raise ValueError("Grid and mission movement modes must agree.")
    movement = (
        GridMovement.EIGHT_DIRECTIONS
        if grid.movement_mode == MovementMode.EIGHT
        else GridMovement.FOUR_DIRECTIONS
    )
    environment = GridEnvironment(
        grid.rows, grid.cols, movement, grid.start.as_tuple(), grid.goal.as_tuple()
    )
    for cell in grid.cells:
        environment.set_cell(
            cell.point.as_tuple(),
            is_blocked=cell.blocked,
            terrain_cost=cell.terrain_cost,
            risk_score=cell.risk_score,
            energy_cost=cell.energy_cost,
        )
    # GridEnvironment uses an edit counter. The frozen adapter needs the saved map revision.
    environment._version = mission.environment_revision
    return OffloadedNavigation(
        environment,
        environment_id=environment_id,
        cell_size_m=grid.cell_size_m,
        constraints=mission,
    )
