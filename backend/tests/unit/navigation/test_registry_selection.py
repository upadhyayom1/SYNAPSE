import pytest
from app.navigation.grid import GridEnvironment, MovementMode
from app.navigation.registry import (
    list_algorithms,
    get_metadata,
    get_algorithm_class,
    select_algorithm,
    AGENT_PROFILES,
)


def test_registry_contains_all_seven_algorithms():
    all_algos = list_algorithms()
    expected = {
        "bfs",
        "dijkstra",
        "astar",
        "weighted_astar",
        "risk_astar",
        "multiobj_astar",
        "dstar_lite",
    }
    assert expected == set(all_algos.keys())
    for algo_id in expected:
        meta = get_metadata(algo_id)
        assert meta is not None
        cls = get_algorithm_class(algo_id)
        assert cls is not None


def test_selection_deterministic():
    env = GridEnvironment(rows=10, cols=10)
    for agent_id in AGENT_PROFILES:
        res1 = select_algorithm(env, agent_id)
        res2 = select_algorithm(env, agent_id)
        assert res1 == res2, f"Selection not deterministic for {agent_id}"


def test_agent_profiles_select_appropriate_algorithms():
    env = GridEnvironment(rows=10, cols=10)
    # Optimizer profile
    opt_algo, _, _ = select_algorithm(env, "optimizer")
    assert opt_algo in {"astar", "weighted_astar", "bfs", "dijkstra"}

    # Safety profile
    safety_algo, _, _ = select_algorithm(env, "safety")
    assert safety_algo in {"risk_astar", "multiobj_astar"}

    # Adaptive profile
    adaptive_algo, _, _ = select_algorithm(env, "adaptive")
    assert adaptive_algo in {"dstar_lite", "astar", "dijkstra"}
