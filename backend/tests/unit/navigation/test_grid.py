import pytest
from backend.app.navigation import GridEnvironment, Cell, MovementMode


def test_initialization_default():$env:PYTHONPATH = "$PWD\.."
    env = GridEnvironment()
    assert env.rows == 20
    assert env.cols == 20
    assert env.movement == MovementMode.FOUR_DIRECTIONS
    assert env.start == (0, 0)
    assert env.goal == (19, 19)
    assert env.version == 1
    # start/goal cells should not be blocked
    assert not env.get_cell(env.start).is_blocked
    assert not env.get_cell(env.goal).is_blocked


def test_custom_dimensions_and_movement():
    env = GridEnvironment(rows=10, cols=15, movement=MovementMode.EIGHT_DIRECTIONS, start=(1, 2), goal=(8, 12))
    assert env.rows == 10
    assert env.cols == 15
    assert env.movement == MovementMode.EIGHT_DIRECTIONS
    assert env.start == (1, 2)
    assert env.goal == (8, 12)
    # version increments after init and start/goal validation (still 1)
    assert env.version == 1


def test_invalid_coordinates_raise():
    with pytest.raises(ValueError):
        GridEnvironment(rows=5, cols=5, start=(5, 0))  # out of bounds
    with pytest.raises(ValueError):
        GridEnvironment(rows=5, cols=5, goal=(-1, 0))


def test_obstacle_placement_and_version():
    env = GridEnvironment()
    original_version = env.version
    env.add_obstacle((5, 5))
    assert env.get_cell((5, 5)).is_blocked
    assert env.version == original_version + 1
    env.remove_obstacle((5, 5))
    assert not env.get_cell((5, 5)).is_blocked
    assert env.version == original_version + 2


def test_set_cell_properties_and_version():
    env = GridEnvironment()
    v = env.version
    env.set_cell((3, 3), terrain_cost=2.5, risk_score=4.0, energy_cost=3.0)
    cell = env.get_cell((3, 3))
    assert cell.terrain_cost == 2.5
    assert cell.risk_score == 4.0
    assert cell.energy_cost == 3.0
    assert env.version == v + 1


def test_start_goal_management():
    env = GridEnvironment()
    env.set_start((2, 2))
    assert env.start == (2, 2)
    env.set_goal((17, 17))
    assert env.goal == (17, 17)
    # cannot set start or goal on a blocked cell
    env.add_obstacle((1, 1))
    with pytest.raises(ValueError):
        env.set_start((1, 1))
    env.add_obstacle((18, 18))
    with pytest.raises(ValueError):
        env.set_goal((18, 18))


def test_four_direction_neighbors():
    env = GridEnvironment(rows=3, cols=3, movement=MovementMode.FOUR_DIRECTIONS)
    # center cell should have 4 neighbours
    neigh = env.neighbors((1, 1))
    assert set(neigh) == {(0, 1), (2, 1), (1, 0), (1, 2)}
    # corner cell should have 2 neighbours
    assert set(env.neighbors((0, 0))) == {(1, 0), (0, 1)}


def test_eight_direction_neighbors_without_corner_cutting():
    env = GridEnvironment(rows=3, cols=3, movement=MovementMode.EIGHT_DIRECTIONS)
    # block orthogonal cells to test corner cutting
    env.add_obstacle((0, 1))
    env.add_obstacle((1, 0))
    # From (0,0) diagonal (1,1) should be disallowed due to corner blocking
    assert (1, 1) not in env.neighbors((0, 0))
    # Clear blockers; diagonal should appear
    env.remove_obstacle((0, 1))
    env.remove_obstacle((1, 0))
    assert (1, 1) in env.neighbors((0, 0))


def test_random_generation_reproducibility():
    env1 = GridEnvironment(rows=5, cols=5, movement=MovementMode.FOUR_DIRECTIONS)
    env1.randomize(obstacle_density=0.2, seed=42, ensure_path=False)
    env2 = GridEnvironment(rows=5, cols=5, movement=MovementMode.FOUR_DIRECTIONS)
    env2.randomize(obstacle_density=0.2, seed=42, ensure_path=False)
    # Compare a few cell attributes to ensure same random layout
    for r in range(5):
        for c in range(5):
            cell1 = env1.get_cell((r, c))
            cell2 = env2.get_cell((r, c))
            assert cell1.is_blocked == cell2.is_blocked
            if not cell1.is_blocked:
                assert cell1.terrain_cost == pytest.approx(cell2.terrain_cost)
                assert cell1.risk_score == pytest.approx(cell2.risk_score)
                assert cell1.energy_cost == pytest.approx(cell2.energy_cost)


def test_snapshot_is_deep_copy():
    env = GridEnvironment()
    env.add_obstacle((2, 2))
    snap = env.snapshot()
    # Mutate original after snapshot
    env.remove_obstacle((2, 2))
    assert snap.get_cell((2, 2)).is_blocked  # snapshot should still have obstacle
    # Ensure version is preserved
    assert snap.version == env.version - 1
