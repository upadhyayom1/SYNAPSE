import pytest
from backend.app.navigation.grid import GridEnvironment, MovementMode
from backend.app.navigation.algorithms import (
    WeightedAStar,
    RiskAwareAStar,
    MultiObjectiveAStar,
    DStarLite,
    Dijkstra,
)


def make_grid(rows=5, cols=5, movement=MovementMode.FOUR_DIRECTIONS):
    return GridEnvironment(rows=rows, cols=cols, movement=movement)


def test_weighted_a_star_finds_path_and_explores_fewer_nodes():
    env = make_grid(rows=5, cols=5)
    start, goal = (0, 0), (4, 4)
    # Standard Dijkstra as baseline for node count
    d_result = Dijkstra()(env, start, goal)
    w_result = WeightedAStar(weight=2.0)(env, start, goal)
    assert w_result.found
    assert w_result.cost is not None
    # Weighted A* should explore no more nodes than Dijkstra in this simple empty grid
    assert w_result.nodes_explored <= d_result.nodes_explored


def test_risk_aware_a_star_obeys_hard_risk_constraint():
    env = make_grid(rows=3, cols=3)
    # Set a high risk cell in the middle
    env.set_cell((1, 1), risk_score=9.0)
    # Set max_cell_risk that blocks the middle cell
    algo = RiskAwareAStar(risk_weight=1.0, max_cell_risk=5.0)
    result = algo(env, (0, 0), (2, 2))
    assert result.found
    # Path should not go through (1,1)
    assert (1, 1) not in result.path


def test_multi_objective_a_star_weighted_sum():
    env = make_grid(rows=2, cols=2)
    # Make (0,1) expensive in terrain and risk, cheaper path is down then right
    env.set_cell((0, 1), terrain_cost=5.0, risk_score=5.0, energy_cost=5.0)
    algo = MultiObjectiveAStar(alpha=1.0, beta=1.0, gamma=1.0, delta=1.0)
    result = algo(env, (0, 0), (1, 1))
    assert result.found
    # Expected optimal path avoids (0,1)
    assert result.path == [(0, 0), (1, 0), (1, 1)]
    # Compute expected cost manually
    # move down: distance 1, terrain 1, risk 0, energy 1
    # move right: same
    expected = (1 * 1 + 1 * 1 + 0 * 1 + 1 * 1) + (1 * 1 + 1 * 1 + 0 * 1 + 1 * 1)
    assert result.cost == pytest.approx(expected)


def test_dstar_lite_replans_after_obstacle_change():
    env = make_grid(rows=3, cols=3)
    start, goal = (0, 0), (2, 2)
    algo = DStarLite()
    first = algo(env, start, goal)
    assert first.found
    assert (1, 1) in first.path  # central diagonal in empty grid
    # Add obstacle blocking the central cell
    env.add_obstacle((1, 1))
    second = algo(env, start, goal)
    assert second.found
    # New path should avoid (1,1)
    assert (1, 1) not in second.path
    # Ensure path length is still reasonable (>= Manhattan distance)
    assert len(second.path) - 1 >= 4
