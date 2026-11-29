"""Navigation wrappers delegating strictly to Member 3's NavigationPort."""

from __future__ import annotations

import json
import math
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.agents.objectives import validate_objective_params
from app.schemas.common import GridPoint, PlannerType
from app.schemas.navigation import (
    EvaluatePathRequest,
    GeneratePathRequest,
    PathResultAdapter,
)
from app.tools.context import ToolExecutionContext, build_eval_cache_key

_ALLOWED_ALGO_PARAM_KEYS = frozenset(
    {"weight", "risk_weight", "max_cell_risk", "alpha", "beta", "gamma", "delta"}
)


class _GeneratePathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    algorithm: PlannerType | None = Field(
        default=None,
        description="Permitted planner algorithm ID. Defaults to agent defaultPlanner.",
    )
    algorithm_params: dict[str, float] = Field(
        default_factory=dict,
        description="Optional nonnegative finite planner parameters (e.g. weight, risk_weight).",
    )
    objective_params_override: dict[str, float] = Field(
        default_factory=dict,
        description="Optional validated objective parameter tweaks within agent objective.",
    )
    parent_candidate_id: str | None = Field(
        default=None,
        max_length=128,
        description="Prior own candidateId when refining a candidate in REFINEMENT phase.",
    )

    @field_validator("algorithm_params")
    @classmethod
    def _validate_algo_params(cls, value: dict[str, float]) -> dict[str, float]:
        for key, raw in value.items():
            if key not in _ALLOWED_ALGO_PARAM_KEYS:
                raise ValueError(f"Unsupported algorithm parameter '{key}'.")
            val = float(raw)
            if not math.isfinite(val) or val < 0.0:
                raise ValueError(f"Algorithm parameter '{key}' must be finite and non-negative.")
            if key == "weight" and val < 1.0:
                raise ValueError("Weighted A* 'weight' must be >= 1.0.")
        return value


class _EvaluatePathInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: str = Field(
        min_length=1,
        max_length=128,
        description="Candidate ID to re-verify or evaluate.",
    )
    coordinates: list[list[int]] | None = Field(
        default=None,
        max_length=2500,
        description="Optional explicit [[row, col], ...] path if evaluating a modified route.",
    )

    @field_validator("coordinates")
    @classmethod
    def _validate_coords(cls, value: list[list[int]] | None) -> list[list[int]] | None:
        if value is None:
            return None
        if len(value) == 0:
            raise ValueError("coordinates cannot be empty when supplied.")
        for item in value:
            if len(item) != 2 or item[0] < 0 or item[1] < 0:
                raise ValueError("Each coordinate must be a non-negative [row, col] pair.")
        return value


def _summarize_path_result(res: PathResultAdapter) -> dict[str, Any]:
    path = res.path or []
    if len(path) <= 24:
        preview = [[p.row, p.col] for p in path]
    else:
        preview = (
            [[p.row, p.col] for p in path[:10]]
            + [[-1, -1]]
            + [[p.row, p.col] for p in path[-10:]]
        )
    return {
        "candidateId": res.candidate_id,
        "agentId": res.agent_id,
        "revision": res.revision,
        "parentCandidateId": res.parent_candidate_id,
        "environmentRevision": res.environment_revision,
        "algorithm": res.algorithm.value,
        "objective": res.objective.value,
        "status": res.status.value,
        "pathLengthCells": len(path),
        "pathPreview": preview,
        "pathHash": res.path_hash,
        "verification": res.verification.model_dump(by_alias=True) if res.verification else None,
    }


def build_navigation_tools(ctx: ToolExecutionContext) -> list[StructuredTool]:
    """Build ``generate_path`` and ``evaluate_path`` wrapping NavigationPort."""

    async def _generate_path(
        algorithm: PlannerType | None = None,
        algorithm_params: dict[str, float] | None = None,
        objective_params_override: dict[str, float] | None = None,
        parent_candidate_id: str | None = None,
    ) -> str:
        chosen_algo = algorithm or ctx.agent_config.default_planner
        if chosen_algo not in ctx.agent_config.allowed_planners:
            raise ValueError(
                f"Planner '{chosen_algo.value}' is not permitted for agent '{ctx.agent_id}'."
            )

        merged_obj_params = validate_objective_params(
            ctx.agent_config.objective,
            {**ctx.agent_config.objective_params, **(objective_params_override or {})},
        )

        if parent_candidate_id is not None:
            parent = ctx.generated_candidates.get(parent_candidate_id)
            if parent is None or parent.agent_id != ctx.agent_id:
                raise ValueError(
                    f"parent_candidate_id '{parent_candidate_id}' is not an owned candidate."
                )

        merged_algo_params = {
            **ctx.agent_config.planner_params,
            **(algorithm_params or {}),
        }
        req = GeneratePathRequest(
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            environment_revision=ctx.environment_revision,
            objective=ctx.agent_config.objective,
            objective_params=merged_obj_params,
            algorithm=chosen_algo,
            algorithm_params=merged_algo_params,
            parent_candidate_id=parent_candidate_id,
            revision=ctx.next_candidate_revision(),
        )
        result = await ctx.navigation.generate(req)
        if result.agent_id != ctx.agent_id:
            raise ValueError("NavigationPort returned a candidate with mismatched agent_id.")
        if result.environment_revision != ctx.environment_revision:
            raise ValueError("NavigationPort returned a stale environment revision.")

        ctx.generated_candidates[result.candidate_id] = result
        if result.verification is not None:
            ctx.evidence_store[result.verification.evidence_id] = result.verification
            if result.path:
                cache_key = build_eval_cache_key(
                    result.environment_revision, result.path, result.objective
                )
                ctx.eval_cache[cache_key] = result.verification

        return json.dumps(_summarize_path_result(result), separators=(",", ":"))

    async def _evaluate_path(
        candidate_id: str,
        coordinates: list[list[int]] | None = None,
    ) -> str:
        candidate = ctx.get_visible_candidate(candidate_id)
        if candidate is None:
            raise ValueError(
                f"Candidate '{candidate_id}' not found in current session and revision."
            )

        if coordinates is not None:
            points = [GridPoint(row=r, col=c) for r, c in coordinates]
        elif candidate.path:
            points = list(candidate.path)
        else:
            raise ValueError(f"Candidate '{candidate_id}' has no coordinates to evaluate.")

        cache_key = build_eval_cache_key(
            ctx.environment_revision, points, candidate.objective
        )
        cached = ctx.eval_cache.get(cache_key)
        if cached is not None:
            ctx.evidence_store[cached.evidence_id] = cached
            return cached.model_dump_json(by_alias=True)

        req = EvaluatePathRequest(
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            environment_revision=ctx.environment_revision,
            candidate_id=candidate_id,
            path=points,
            objective=candidate.objective,
            algorithm=candidate.algorithm,
        )
        verification = await ctx.navigation.evaluate(req)
        if verification.environment_revision != ctx.environment_revision:
            raise ValueError("Verifier returned stale environment revision.")
        ctx.evidence_store[verification.evidence_id] = verification
        ctx.eval_cache[cache_key] = verification
        return verification.model_dump_json(by_alias=True)

    return [
        StructuredTool.from_function(
            coroutine=_generate_path,
            name="generate_path",
            description=(
                "Invoke the deterministic navigation engine with a permitted planner and "
                "receive a verified candidateId, evidenceId, and metrics."
            ),
            args_schema=_GeneratePathInput,
        ),
        StructuredTool.from_function(
            coroutine=_evaluate_path,
            name="evaluate_path",
            description=(
                "Independently verify a candidate path or coordinate sequence against the "
                "frozen environment revision and mission constraints."
            ),
            args_schema=_EvaluatePathInput,
        ),
    ]
