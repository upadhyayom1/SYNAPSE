import pytest
from backend.app.navigation.grid import GridEnvironment, MovementMode
from backend.app.navigation.algorithms import BFS, Dijkstra, AStar


def make_empty_grid(rows=5, cols=5, movement=MovementMode.FOUR_DIRECTIONS):
    env = GridEnvironment(rows=rows, cols=cols, movement=movement)
    return env


def test_bfs_simple_path():
    env = make_empty_grid(rows=3, cols=3)
    start = (0, 0)
    goal = (2, 2)
    result = BFS()(env, start, goal)
    assert result.found
    # BFS should find shortest Manhattan distance = 4 moves
    assert len(result.path) - 1 == 4
    assert result.cost == 4  # number of steps
    # Path should start and end correctly
    assert result.path[0] == start
    assert result.path[-1] == goal


def test_bfs_unreachable():
    env = make_empty_grid(rows=3, cols=3)
    env.add_obstacle((0, 1))
    env.add_obstacle((1, 0))
    # Start is trapped (cannot move)
    result = BFS()(env, (0, 0), (2, 2))
    assert not result.found
    assert result.path is None
    assert result.cost is None


def test_dijkstra_weighted_path():
    env = make_empty_grid(rows=2, cols=2)
    # Set higher terrain cost on (0,1) so optimal path goes through (1,0) then (1,1)
    env.set_cell((0, 1), terrain_cost=5.0)
    start = (0, 0)
    goal = (1, 1)
    result = Dijkstra()(env, start, goal)
    assert result.found
    # Expected path: (0,0) -> (1,0) -> (1,1)
    assert result.path == [(0, 0), (1, 0), (1, 1)]
    # Cost = move down (1*1) + move right (1*1) = 2.0
    assert result.cost == pytest.approx(2.0)


def test_a_star_consistency_with_dijkstra():
    env = make_empty_grid(rows=5, cols=5, movement=MovementMode.EIGHT_DIRECTIONS)
    # Random terrain costs
    env.set_cell((2, 2), terrain_cost=3.0)
    start = (0, 0)
    goal = (4, 4)
    d_result = Dijkstra()(env, start, goal)
    a_result = AStar()(env, start, goal)
    assert d_result.found and a_result.found
    # Costs should be equal (A* with admissible heuristic)
    assert a_result.cost == pytest.approx(d_result.cost)
    # Paths may differ but cost same
    assert len(a_result.path) >= 2

