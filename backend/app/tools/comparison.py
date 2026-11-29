"""Deterministic candidate comparison tool using verified metrics only."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DebatePhase
from app.tools.context import ToolExecutionContext


class _ComparePathsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_ids: list[str] = Field(
        min_length=2,
        max_length=8,
        description="Two to eight visible candidateIds from the current session and revision.",
    )


def build_comparison_tools(ctx: ToolExecutionContext) -> list[StructuredTool]:
    """Build ``compare_paths`` enforcing the proposal barrier and revision freshness."""

    async def _compare_paths(candidate_ids: list[str]) -> str:
        if ctx.phase == DebatePhase.PROPOSAL:
            raise PermissionError("compare_paths is forbidden before the proposal barrier.")

        rows: list[dict[str, Any]] = []
        for cid in candidate_ids:
            cand = ctx.get_visible_candidate(cid)
            if cand is None:
                raise ValueError(
                    f"Candidate '{cid}' is not visible in this session and revision."
                )
            ver = cand.verification
            metrics = ver.metrics if ver else None
            rows.append(
                {
                    "candidateId": cand.candidate_id,
                    "agentId": cand.agent_id,
                    "revision": cand.revision,
                    "algorithm": cand.algorithm.value,
                    "objective": cand.objective.value,
                    "status": cand.status.value,
                    "valid": ver.valid if ver else False,
                    "evidenceId": ver.evidence_id if ver else None,
                    "metrics": metrics.model_dump(by_alias=True) if metrics else None,
                }
            )

        return json.dumps(
            {
                "environmentRevision": ctx.environment_revision,
                "comparisons": rows,
            },
            separators=(",", ":"),
        )

    return [
        StructuredTool.from_function(
            coroutine=_compare_paths,
            name="compare_paths",
            description=(
                "Compare two or more verified candidate paths side-by-side using deterministic "
                "metrics (only available after the proposal barrier)."
            ),
            args_schema=_ComparePathsInput,
        )
    ]
