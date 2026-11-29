"""Deterministic scenario and navigation PathResultAdapter/VerificationResultAdapter fixtures."""

from __future__ import annotations

from app.schemas.agent import AgentConfig, ModelProfile
from app.schemas.common import GridPoint, MovementMode, ObjectiveType, PlannerType, stable_digest
from app.schemas.judge import JudgeConfig, JudgeWeights, MissionPreset, build_scenario_anchors
from app.schemas.navigation import (
    EnvironmentSummary,
    MissionConstraints,
    PathResultAdapter,
    PathSearchStatus,
    VerificationResultAdapter,
    VerifiedMetrics,
    ViolationRecord,
)
from app.schemas.orchestration import DebateConfig, ExecutionBudgets


def make_environment_summary(
    *,
    env_id: str = "env_corridor_01",
    revision: int = 1,
    rows: int = 20,
    cols: int = 20,
) -> EnvironmentSummary:
    """Create a valid 20x20 EnvironmentSummary fixture with corridor start, goal, and checkpoint."""
    obstacles = [(r, 9) for r in range(2, 16) if r not in (5, 13)]
    return EnvironmentSummary(
        environment_id=env_id,
        environment_revision=revision,
        rows=rows,
        cols=cols,
        cell_size_m=1.0,
        movement_mode=MovementMode.FOUR,
        start=GridPoint(row=5, col=2),
        goal=GridPoint(row=5, col=17),
        checkpoints=[GridPoint(row=5, col=12)],
        obstacle_count=len(obstacles),
        obstacle_density=round(len(obstacles) / float(rows * cols), 4),
        has_weighted_terrain=False,
        has_risk=True,
        has_energy=True,
        is_dynamic=False,
        summary_notes="20x20 corridor environment with hazard lane at row 5 and detour at row 13.",
    )


def make_mission_constraints(
    env: EnvironmentSummary,
    *,
    mission_profile: str = "balanced",
) -> MissionConstraints:
    """Create MissionConstraints bound to `env.environment_revision`."""
    return MissionConstraints(
        environment_revision=env.environment_revision,
        mission_profile=mission_profile,
        allowed_movement=MovementMode.FOUR,
        robot_radius_m=0.3,
        robot_speed_mps=1.0,
        turn_delay_s=0.5,
        min_clearance_m=0.25,
        max_distance_m=60.0,
        max_travel_time_s=90.0,
        require_checkpoints=True,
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
    path: list[GridPoint] | list[tuple[int, int]] | None = None,
    status: PathSearchStatus = PathSearchStatus.FOUND,
    valid: bool = True,
    violations: list[ViolationRecord] | None = None,
    distance_m: float = 15.0,
    turns: int = 2,
    travel_time_s: float = 16.0,
    energy: float = 15.4,
    min_clearance_m: float = 1.0,
    compute_ms: float = 2.0,
    objective_cost: float = 15.0,
    evidence_id: str | None = None,
) -> PathResultAdapter:
    """Construct a typed PathResultAdapter + VerificationResultAdapter fixture."""
    if path is not None:
        points = [
            p if isinstance(p, GridPoint) else GridPoint(row=p[0], col=p[1])
            for p in path
        ]
    elif status == PathSearchStatus.FOUND:
        points = [GridPoint(row=5, col=c) for c in range(2, 18)]
    else:
        points = None

    path_hash = (
        stable_digest([(p.row, p.col) for p in points], environment_revision)
        if points is not None
        else None
    )
    ev_id = evidence_id or f"ev_{candidate_id}_r{revision}"

    metrics = (
        VerifiedMetrics(
            distance_m=distance_m,
            turns=turns,
            travel_time_s=travel_time_s,
            energy=energy,
            min_clearance_m=min_clearance_m,
            objective_cost=objective_cost,
            nodes_expanded=42,
            nodes_generated=88,
            compute_ms=compute_ms,
        )
        if status == PathSearchStatus.FOUND
        else None
    )

    verification = VerificationResultAdapter(
        evidence_id=ev_id,
        valid=valid,
        environment_revision=environment_revision,
        violations=violations or [],
        metrics=metrics,
    )

    return PathResultAdapter(
        candidate_id=candidate_id,
        agent_id=agent_id,
        revision=revision,
        parent_candidate_id=parent_candidate_id,
        environment_revision=environment_revision,
        algorithm=algorithm,
        objective=objective,
        status=status,
        path=points,
        path_hash=path_hash,
        verification=verification,
    )


def make_agents(count: int = 3) -> list[AgentConfig]:
    """Build 1..8 configured competing agents with distinct objectives and colors."""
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
            PlannerType.RISK_ASTAR,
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
            PlannerType.MULTIOBJ_ASTAR,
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
            model_profile=ModelProfile(provider="fake", model_id="deterministic-fake-v1"),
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
    env = make_environment_summary()
    constraints = make_mission_constraints(env, mission_profile=preset.value)
    anchors = build_scenario_anchors(env, constraints)
    judge = (
        JudgeConfig(
            preset=MissionPreset.CUSTOM,
            weights=custom_weights,
            anchors=anchors,
            score_tolerance=score_tolerance,
            model_profile=ModelProfile(provider="fake", model_id="deterministic-fake-v1"),
        )
        if custom_weights is not None
        else JudgeConfig.from_preset(
            preset,
            anchors=anchors,
            score_tolerance=score_tolerance,
            model_profile=ModelProfile(provider="fake", model_id="deterministic-fake-v1"),
        )
    )
    return DebateConfig(
        session_id=session_id,
        attempt=1,
        environment_summary=env,
        mission_constraints=constraints,
        agents=make_agents(agent_count),
        judge=judge,
        budgets=budgets or ExecutionBudgets(max_rounds=max_rounds),
        pause_mode=pause_mode,  # type: ignore[arg-type]
    )
