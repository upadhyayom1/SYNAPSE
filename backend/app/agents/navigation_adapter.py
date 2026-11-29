"""Adapter bridging Member 3's GridEnvironment and algorithms to NavigationPort."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from app.agents.ports import NavigationPort
from app.navigation.grid import GridEnvironment
from app.navigation.grid import MovementMode as NavMovementMode
from app.navigation.registry import get_algorithm_class
from app.schemas.common import GridPoint, MovementMode, ObjectiveType, PlannerType, new_opaque_id
from app.schemas.navigation import (
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    MissionConstraints,
    PathResultAdapter,
    PathSearchStatus,
    VerificationResultAdapter,
    VerifiedMetrics,
    ViolationRecord,
)


def _hash_path(points: list[GridPoint]) -> str:
    raw = json.dumps([[p.row, p.col] for p in points], separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _min_clearance_for_cell(env: GridEnvironment, pt: tuple[int, int], cell_size_m: float) -> float:
    """Compute grid Chebyshev/Euclidean distance to nearest blocked cell (capped at grid span)."""
    r0, c0 = pt
    min_dist_cells: float | None = None
    for r in range(env.rows):
        for c in range(env.cols):
            if env.get_cell((r, c)).is_blocked:
                d = math.hypot(r - r0, c - c0)
                if min_dist_cells is None or d < min_dist_cells:
                    min_dist_cells = d
    if min_dist_cells is None:
        return float(max(env.rows, env.cols)) * cell_size_m
    return min_dist_cells * cell_size_m


def _verify_and_measure(
    env: GridEnvironment,
    *,
    points: list[GridPoint],
    constraints: MissionConstraints,
    cell_size_m: float,
    nodes_expanded: int,
    compute_ms: float,
    objective_cost: float,
) -> VerificationResultAdapter:
    violations: list[ViolationRecord] = []
    if not points:
        violations.append(
            ViolationRecord(code="EMPTY_PATH", message="Path contains no coordinates.")
        )
        return VerificationResultAdapter(
            evidence_id=new_opaque_id("ev"),
            valid=False,
            environment_revision=env.version,
            violations=violations,
            metrics=None,
        )

    if points[0].as_tuple() != env.start:
        violations.append(
            ViolationRecord(
                code="START_MISMATCH",
                message=f"Path starts at {points[0].as_tuple()}, expected {env.start}.",
                cell=points[0],
            )
        )
    if points[-1].as_tuple() != env.goal:
        violations.append(
            ViolationRecord(
                code="GOAL_MISMATCH",
                message=f"Path ends at {points[-1].as_tuple()}, expected {env.goal}.",
                cell=points[-1],
            )
        )

    distance_m = 0.0
    turns = 0
    travel_time_s = 0.0
    energy = 0.0
    min_clearance_m = float("inf")
    risk_sum = 0.0
    max_risk_obs = 0.0
    prev_heading: tuple[int, int] | None = None

    for idx, gp in enumerate(points):
        pt = gp.as_tuple()
        if not (0 <= gp.row < env.rows and 0 <= gp.col < env.cols):
            violations.append(
                ViolationRecord(
                    code="OUT_OF_BOUNDS",
                    message=f"Cell {pt} out of bounds for {env.rows}x{env.cols}.",
                    cell=gp,
                )
            )
            continue

        cell = env.get_cell(pt)
        if cell.is_blocked:
            violations.append(
                ViolationRecord(
                    code="OBSTACLE_COLLISION",
                    message=f"Cell {pt} is blocked.",
                    cell=gp,
                )
            )
        if constraints.max_cell_risk is not None and cell.risk_score > constraints.max_cell_risk:
            violations.append(
                ViolationRecord(
                    code="RISK_LIMIT_EXCEEDED",
                    message=(
                        f"Cell {pt} risk {cell.risk_score} exceeds max {constraints.max_cell_risk}."
                    ),
                    cell=gp,
                )
            )

        risk_sum += cell.risk_score
        if cell.risk_score > max_risk_obs:
            max_risk_obs = cell.risk_score
        clearance = _min_clearance_for_cell(env, pt, cell_size_m)
        if clearance < min_clearance_m:
            min_clearance_m = clearance

        if idx > 0:
            prev = points[idx - 1].as_tuple()
            dr = gp.row - prev[0]
            dc = gp.col - prev[1]
            if abs(dr) > 1 or abs(dc) > 1 or (dr == 0 and dc == 0):
                violations.append(
                    ViolationRecord(
                        code="NON_ADJACENT_STEP",
                        message=f"Illegal step from {prev} to {pt}.",
                        cell=gp,
                    )
                )
            elif abs(dr) == 1 and abs(dc) == 1:
                if env.movement != NavMovementMode.EIGHT_DIRECTIONS:
                    violations.append(
                        ViolationRecord(
                            code="ILLEGAL_DIAGONAL",
                            message=f"Diagonal step {prev}->{pt} disallowed in four-way mode.",
                            cell=gp,
                        )
                    )
                elif (
                    env.get_cell((prev[0], gp.col)).is_blocked
                    or env.get_cell((gp.row, prev[1])).is_blocked
                ):
                    violations.append(
                        ViolationRecord(
                            code="CORNER_CUTTING",
                            message=f"Diagonal step {prev}->{pt} cuts an obstacle corner.",
                            cell=gp,
                        )
                    )

            step_len_m = math.hypot(dr, dc) * cell_size_m
            distance_m += step_len_m
            heading = (dr, dc)
            turn_added = 0
            if prev_heading is not None and heading != prev_heading:
                turns += 1
                turn_added = 1
            prev_heading = heading

            eff_speed = max(0.1, constraints.robot_speed_mps / max(0.1, cell.terrain_cost))
            travel_time_s += (step_len_m / eff_speed) + (turn_added * constraints.turn_delay_s)
            energy += step_len_m * cell.energy_cost + (turn_added * 0.25)

    if not math.isfinite(min_clearance_m):
        min_clearance_m = 0.0

    if min_clearance_m < constraints.min_clearance_m:
        violations.append(
            ViolationRecord(
                code="INSUFFICIENT_CLEARANCE",
                message=(
                    f"min_clearance_m={min_clearance_m:.2f} below required "
                    f"{constraints.min_clearance_m:.2f}."
                ),
            )
        )
    if constraints.max_distance_m is not None and distance_m > constraints.max_distance_m:
        violations.append(
            ViolationRecord(
                code="MAX_DISTANCE_EXCEEDED",
                message=f"distance_m={distance_m:.2f} exceeds {constraints.max_distance_m:.2f}.",
            )
        )
    if constraints.max_travel_time_s is not None and travel_time_s > constraints.max_travel_time_s:
        violations.append(
            ViolationRecord(
                code="MAX_TIME_EXCEEDED",
                message=(
                    f"travel_time_s={travel_time_s:.2f} exceeds "
                    f"{constraints.max_travel_time_s:.2f}."
                ),
            )
        )
    if constraints.max_energy is not None and energy > constraints.max_energy:
        violations.append(
            ViolationRecord(
                code="MAX_ENERGY_EXCEEDED",
                message=f"energy={energy:.2f} exceeds {constraints.max_energy:.2f}.",
            )
        )

    metrics = VerifiedMetrics(
        distance_m=round(distance_m, 6),
        turns=turns,
        travel_time_s=round(travel_time_s, 6),
        energy=round(energy, 6),
        min_clearance_m=round(min_clearance_m, 6),
        objective_cost=round(objective_cost, 6),
        nodes_expanded=max(0, nodes_expanded),
        compute_ms=round(max(0.0, compute_ms), 6),
        mean_risk=round(risk_sum / len(points), 6),
        max_cell_risk_observed=round(max_risk_obs, 6),
    )
    return VerificationResultAdapter(
        evidence_id=new_opaque_id("ev"),
        valid=len(violations) == 0,
        environment_revision=env.version,
        verifier_version="adapter-1.0.0",
        violations=violations,
        metrics=metrics,
    )


class GridNavigationPortAdapter(NavigationPort):
    """Concrete NavigationPort adapter backed by Member 3's GridEnvironment & algorithms."""

    def __init__(
        self,
        env: GridEnvironment,
        *,
        environment_id: str = "env_default",
        cell_size_m: float = 1.0,
        constraints: MissionConstraints | None = None,
    ) -> None:
        self._env = env.snapshot()
        self._environment_id = environment_id
        self._cell_size_m = cell_size_m
        movement = (
            MovementMode.EIGHT
            if self._env.movement == NavMovementMode.EIGHT_DIRECTIONS
            else MovementMode.FOUR
        )
        self._constraints = constraints or MissionConstraints(
            environment_revision=self._env.version,
            allowed_movement=movement,
        )

    def _validate_revision(self, revision: int) -> None:
        if revision != self._env.version:
            raise ValueError(
                f"Requested revision {revision} does not match frozen revision "
                f"{self._env.version}."
            )

    async def get_environment_summary(
        self,
        session_id: str,
        environment_revision: int,
    ) -> EnvironmentSummary:
        self._validate_revision(environment_revision)
        env = self._env
        total = env.rows * env.cols
        blocked = sum(
            1
            for r in range(env.rows)
            for c in range(env.cols)
            if env.get_cell((r, c)).is_blocked
        )
        has_terrain = any(
            env.get_cell((r, c)).terrain_cost != 1.0
            for r in range(env.rows)
            for c in range(env.cols)
        )
        has_risk = any(
            env.get_cell((r, c)).risk_score > 0.0
            for r in range(env.rows)
            for c in range(env.cols)
        )
        has_energy = any(
            env.get_cell((r, c)).energy_cost != 1.0
            for r in range(env.rows)
            for c in range(env.cols)
        )
        has_dyn = any(
            env.get_cell((r, c)).is_dynamic
            for r in range(env.rows)
            for c in range(env.cols)
        )
        return EnvironmentSummary(
            environment_id=self._environment_id,
            environment_revision=env.version,
            rows=env.rows,
            cols=env.cols,
            cell_size_m=self._cell_size_m,
            movement_mode=(
                MovementMode.EIGHT
                if env.movement == NavMovementMode.EIGHT_DIRECTIONS
                else MovementMode.FOUR
            ),
            start=GridPoint.from_tuple(env.start),
            goal=GridPoint.from_tuple(env.goal),
            obstacle_count=blocked,
            obstacle_density=blocked / total,
            has_weighted_terrain=has_terrain,
            has_risk=has_risk,
            has_energy=has_energy,
            is_dynamic=has_dyn,
        )

    async def get_mission_constraints(
        self,
        session_id: str,
        environment_revision: int,
    ) -> MissionConstraints:
        self._validate_revision(environment_revision)
        return self._constraints

    def _build_algorithm(self, request: GeneratePathRequest) -> Any:
        algo_cls = get_algorithm_class(request.algorithm.value)
        params = dict(request.algorithm_params)

        if request.algorithm == PlannerType.WEIGHTED_ASTAR:
            weight = float(
                params.get("weight", request.objective_params.get("heuristic_weight", 1.5))
            )
            return algo_cls(weight=weight)

        if request.algorithm == PlannerType.RISK_ASTAR:
            risk_weight = float(
                params.get("risk_weight", request.objective_params.get("risk_weight", 2.0))
            )
            max_risk = params.get(
                "max_cell_risk",
                request.objective_params.get("max_cell_risk", self._constraints.max_cell_risk),
            )
            return algo_cls(risk_weight=risk_weight, max_cell_risk=max_risk)

        if request.algorithm == PlannerType.MULTIOBJ_ASTAR:
            alpha = float(
                params.get("alpha", request.objective_params.get("distance_weight", 1.0))
            )
            beta = float(
                params.get("beta", request.objective_params.get("terrain_weight", 1.0))
            )
            gamma = float(
                params.get("gamma", request.objective_params.get("risk_weight", 1.0))
            )
            delta = float(
                params.get("delta", request.objective_params.get("energy_weight", 1.0))
            )
            if request.objective == ObjectiveType.SAFETY and "gamma" not in params:
                gamma = max(gamma, 2.0)
            if request.objective == ObjectiveType.ENERGY_EFFICIENCY and "delta" not in params:
                delta = max(delta, 2.0)
            return algo_cls(alpha=alpha, beta=beta, gamma=gamma, delta=delta)

        return algo_cls()

    async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
        self._validate_revision(request.environment_revision)
        algo = self._build_algorithm(request)
        raw_res = algo.search(self._env, self._env.start, self._env.goal)

        if not raw_res.found or raw_res.path is None:
            return PathResultAdapter(
                candidate_id=new_opaque_id("cand"),
                agent_id=request.agent_id,
                revision=request.revision,
                parent_candidate_id=request.parent_candidate_id,
                environment_revision=self._env.version,
                algorithm=request.algorithm,
                algorithm_params=request.algorithm_params,
                objective=request.objective,
                status=PathSearchStatus.INFEASIBLE,
                path=None,
                path_hash=None,
                verification=VerificationResultAdapter(
                    evidence_id=new_opaque_id("ev"),
                    valid=False,
                    environment_revision=self._env.version,
                    verifier_version="adapter-1.0.0",
                    violations=[
                        ViolationRecord(
                            code="NO_ROUTE",
                            message="Planner found no reachable path under constraints.",
                        )
                    ],
                    metrics=None,
                ),
            )

        points = [GridPoint.from_tuple(pt) for pt in raw_res.path]
        verification = _verify_and_measure(
            self._env,
            points=points,
            constraints=self._constraints,
            cell_size_m=self._cell_size_m,
            nodes_expanded=raw_res.nodes_explored,
            compute_ms=raw_res.execution_time_ms,
            objective_cost=float(raw_res.cost or 0.0),
        )
        return PathResultAdapter(
            candidate_id=new_opaque_id("cand"),
            agent_id=request.agent_id,
            revision=request.revision,
            parent_candidate_id=request.parent_candidate_id,
            environment_revision=self._env.version,
            algorithm=request.algorithm,
            algorithm_params=request.algorithm_params,
            objective=request.objective,
            status=PathSearchStatus.FOUND,
            path=points,
            path_hash=_hash_path(points),
            verification=verification,
        )

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
        self._validate_revision(request.environment_revision)
        return _verify_and_measure(
            self._env,
            points=request.path,
            constraints=self._constraints,
            cell_size_m=self._cell_size_m,
            nodes_expanded=0,
            compute_ms=0.0,
            objective_cost=0.0,
        )
