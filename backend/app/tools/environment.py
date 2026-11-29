"""Environment and mission constraint read-only tools."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from app.tools.context import ToolExecutionContext


class _GetEnvironmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_notes: bool = Field(
        default=True,
        description="Whether to include summary notes for the current frozen map revision.",
    )


class _GetConstraintsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


def build_environment_tools(ctx: ToolExecutionContext) -> list[StructuredTool]:
    """Build ``get_environment`` and ``get_constraints`` bound to trusted *ctx*."""

    async def _get_environment(include_notes: bool = True) -> str:
        summary = ctx.environment_summary
        if summary is None:
            summary = await ctx.navigation.get_environment_summary(
                ctx.session_id,
                ctx.environment_revision,
            )
            ctx.environment_summary = summary

        payload: dict[str, Any] = summary.model_dump(by_alias=True)
        if not include_notes:
            payload["summaryNotes"] = ""
        return json.dumps(payload, separators=(",", ":"))

    async def _get_constraints() -> str:
        constraints = ctx.mission_constraints
        if constraints is None:
            constraints = await ctx.navigation.get_mission_constraints(
                ctx.session_id,
                ctx.environment_revision,
            )
            ctx.mission_constraints = constraints
        return constraints.model_dump_json(by_alias=True)

    return [
        StructuredTool.from_function(
            coroutine=_get_environment,
            name="get_environment",
            description=(
                "Read the frozen environment grid dimensions, start, goal, checkpoints, "
                "obstacle density, and terrain/risk flags."
            ),
            args_schema=_GetEnvironmentInput,
        ),
        StructuredTool.from_function(
            coroutine=_get_constraints,
            name="get_constraints",
            description=(
                "Read mandatory robot and mission hard constraints (clearance, max risk, "
                "distance/time/energy budgets, and movement mode)."
            ),
            args_schema=_GetConstraintsInput,
        ),
    ]
