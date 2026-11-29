"""Deterministic scenario and navigation PathResult/VerificationResult test fixtures."""

from __future__ import annotations

from app.schemas.agent import AgentConfig, ModelProfile
from app.schemas.common import stable_digest
from app.schemas.debate import DebateConfig, ExecutionBudgets
from app.schemas.judge import JudgeConfig, JudgeWeights, MissionPreset, build_scenario_anchors
from app.schemas.navigation import (
    Environment,
    GridCell,
    MissionConfig,
    NavigationMetrics,
    ObjectiveType,
    PathOutcome,
    PathResult,
    PlannerType,
    RobotConfig,
    VerificationResult,
    Violation,
)


def make_environment(
    *,
    env_id: str = "env_corridor_01",
    revision: int = 1,
    width: int = 20,
    height: int = 20,
) -> Environment:
    """Create a valid 20x20 grid environment with corridor obstacles and checkpoints."""
    obstacles: list[GridCell] = [(r, 9) for r in range(2, 16) if r not in (5, 13)]
    return Environment(
        id=env_id,
        revision=revision,
        name="Tradeoff Corridor Grid",
        width=width,
        height=height,
        cell_size_m=1.0,
        start=(5, 2),
        goal=(5, 17),
        obstacles=obstacles,
        hazards=[(5, 8), (5, 10)],
        checkpoints=[(5, 12)],
        border_is_obstacle=True,
    )


def make_robot() -> RobotConfig:
    """Create standard test robot configuration."""
    return RobotConfig(
        radius_m=0.3,
        speed_mps=1.0,
        movement_mode="four_way",
        initial_heading="E",
        turn_delay_s=0.5,
        energy_per_meter=1.0,
        energy_per_turn=0.2,
        min_clearance_m=0.25,
    )


def make_mission(env: Environment, *, purpose: str = "balanced") -> MissionConfig:
    """Create mission constraints bound to `env.revision`."""
    return MissionConfig(
        environment_revision=env.revision,
        purpose=purpose,
        require_ordered_checkpoints=True,
        checkpoints=list(env.checkpoints),
        min_clearance_m=0.25,
        max_distance_m=60.0,
        max_travel_time_s=90.0,
    )


def make_path_result(
    *,
    candidate_id: str,
    agent_id: str,
    objective: ObjectiveType,
    algorithm: PlannerType = PlannerType.ASTAR,
    environment_revision: int = 1,
    revision: int = 1,
    parent_candidate_id: str | None = None,
    path: list[GridCell] | None = None,
    outcome: PathOutcome = PathOutcome.FOUND,
    valid: bool = True,
    reaches_goal: bool = True,
    checkpoints_satisfied: bool = True,
    hard_constraints_satisfied: bool = True,
    violations: list[Violation] | None = None,
    distance_m: float = 15.0,
    turns: int = 2,
    travel_time_s: float = 16.0,
    energy: float = 15.4,
    min_clearance_m: float = 1.0,
    compute_ms: float = 2.0,
    objective_cost: float = 15.0,
    planner_proof_infeasible: bool = False,
    evidence_id: str | None = None,
) -> PathResult:
    """Construct a typed PathResult + VerificationResult fixture without running planners."""
    coords = (
        path
        if path is not None
        else ([(5, c) for c in range(2, 18)] if outcome == PathOutcome.FOUND else [])
    )
    path_hash = stable_digest(coords, environment_revision)
    ev_id = evidence_id or f"ev_{candidate_id}_r{revision}"

    metrics = (
        NavigationMetrics(
            distance_m=distance_m,
            turns=turns,
            travel_time_s=travel_time_s,
            energy=energy,
            min_clearance_m=min_clearance_m,
            objective_cost=objective_cost,
            compute_ms=compute_ms,
            nodes_expanded=42,
            nodes_generated=88,
        )
        if outcome == PathOutcome.FOUND
        else None
    )

    verification = VerificationResult(
        evidence_id=ev_id,
        candidate_id=candidate_id,
        valid=valid,
        outcome=outcome,
        violations=violations or [],
        metrics=metrics,
        reaches_goal=reaches_goal,
        checkpoints_satisfied=checkpoints_satisfied,
        hard_constraints_satisfied=hard_constraints_satisfied,
        environment_revision=environment_revision,
        path_hash=path_hash,
    )

    return PathResult(
        candidate_id=candidate_id,
        agent_id=agent_id,
        revision=revision,
        parent_candidate_id=parent_candidate_id,
        environment_revision=environment_revision,
        path=coords,
        algorithm=algorithm,
        objective=objective,
        outcome=outcome,
        verification=verification,
        path_hash=path_hash,
        planner_proof_infeasible=planner_proof_infeasible,
    )


def make_agents(count: int = 3) -> list[AgentConfig]:
    """Build 2..8 configured competing agents with distinct objectives and colors."""
    catalog: list[tuple[str, str, str, ObjectiveType, PlannerType]] = [
        (
            "agent_shortest",
            "Shortest Path Planner",
            "#2563EB",
            ObjectiveType.SHORTEST_PATH,
            PlannerType.ASTAR,
        ),
        (
            "agent_safety",
            "Safety Margin Planner",
            "#16A34A",
            ObjectiveType.SAFETY,
            PlannerType.DIJKSTRA,
        ),
        (
            "agent_fastest",
            "Fastest Travel Planner",
            "#EA580C",
            ObjectiveType.FASTEST_TRAVEL,
            PlannerType.ASTAR,
        ),
        (
            "agent_energy",
            "Energy Optimizer",
            "#7C3AED",
            ObjectiveType.ENERGY_EFFICIENCY,
            PlannerType.DIJKSTRA,
        ),
        (
            "agent_turns",
            "Smooth Heading Planner",
            "#0891B2",
            ObjectiveType.LEAST_TURNS,
            PlannerType.ASTAR,
        ),
        (
            "agent_compute",
            "Bounded Compute Planner",
            "#DB2777",
            ObjectiveType.COMPUTATIONAL_EFFICIENCY,
            PlannerType.WEIGHTED_ASTAR,
        ),
        (
            "agent_balanced",
            "Balanced Strategist",
            "#CA8A04",
            ObjectiveType.BALANCED,
            PlannerType.ASTAR,
        ),
        (
            "agent_custom",
            "Custom Tradeoff Planner",
            "#4F46E5",
            ObjectiveType.CUSTOM,
            PlannerType.ASTAR,
        ),
    ]
    selected = catalog[:count]
    return [
        AgentConfig(
            agent_id=aid,
            name=name,
            color=color,
            role_description=f"Autonomous navigation strategist optimizing {obj.value}.",
            objective=obj,
            allowed_planners=[planner, PlannerType.ASTAR, PlannerType.DIJKSTRA],
            default_planner=planner,
            model_profile=ModelProfile(provider="fixture", model_id="deterministic-fixture-v1"),
        )
        for aid, name, color, obj, planner in selected
    ]


def make_debate_config(
    *,
    session_id: str = "sess_fixture_01",
    agent_count: int = 3,
    preset: MissionPreset = MissionPreset.BALANCED,
    custom_weights: JudgeWeights | None = None,
    max_rounds: int = 3,
    budgets: ExecutionBudgets | None = None,
    pause_mode: str = "wait",
    score_tolerance: float = 2.0,
) -> DebateConfig:
    """Create a complete DebateConfig for isolated deterministic orchestration tests."""
    env = make_environment()
    robot = make_robot()
    mission = make_mission(env, purpose=preset.value)
    anchors = build_scenario_anchors(env, robot, mission)
    judge = (
        JudgeConfig(
            preset=MissionPreset.CUSTOM,
            weights=custom_weights,
            anchors=anchors,
            score_tolerance=score_tolerance,
        )
        if custom_weights is not None
        else JudgeConfig.from_preset(preset, anchors=anchors, score_tolerance=score_tolerance)
    )
    return DebateConfig(
        session_id=session_id,
        attempt=1,
        environment=env,
        robot=robot,
        mission=mission,
        agents=make_agents(agent_count),
        judge=judge,
        budgets=budgets or ExecutionBudgets(max_rounds=max_rounds),
        pause_mode=pause_mode,  # type: ignore[arg-type]
    )
