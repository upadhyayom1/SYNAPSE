"""Phase-scoped tool registration, permission enforcement, and safe invocation."""

from __future__ import annotations

import json
import time
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ValidationError

from app.agents.provider import sanitize_error_text
from app.schemas.trace import ToolCallRecord
from app.tools.comparison import build_comparison_tools
from app.tools.context import ToolExecutionContext
from app.tools.debate import build_debate_tools
from app.tools.environment import build_environment_tools
from app.tools.navigation import build_navigation_tools

_MAX_TOOL_OUTPUT_CHARS = 6000


def _sanitize_args(args: Any) -> dict[str, Any]:
    if not isinstance(args, dict):
        return {"raw": str(args)[:200]}
    out: dict[str, Any] = {}
    for k, v in list(args.items())[:20]:
        key = str(k)[:64]
        if isinstance(v, str):
            out[key] = sanitize_error_text(v)[:200]
        elif isinstance(v, (int, float, bool)) or v is None:
            out[key] = v
        elif isinstance(v, list):
            out[key] = f"list(len={len(v)})" if len(v) > 10 else v
        elif isinstance(v, dict):
            out[key] = {str(sk)[:32]: sv for sk, sv in list(v.items())[:10]}
        else:
            out[key] = str(v)[:120]
    return out


def _bound_output(raw: str) -> str:
    if len(raw) <= _MAX_TOOL_OUTPUT_CHARS:
        return raw
    return raw[: _MAX_TOOL_OUTPUT_CHARS - 20] + "...[truncated]"


class ToolRegistry:
    """Builds and executes phase-permitted StructuredTools for an agent turn."""

    def build_all_tools(self, ctx: ToolExecutionContext) -> dict[str, StructuredTool]:
        """Construct all 9 tools bound to *ctx* keyed by name."""
        all_tools = (
            build_environment_tools(ctx)
            + build_navigation_tools(ctx)
            + build_comparison_tools(ctx)
            + build_debate_tools(ctx)
        )
        return {tool.name: tool for tool in all_tools}

    def get_tools_for_phase(self, ctx: ToolExecutionContext) -> list[StructuredTool]:
        """Return only the tools explicitly permitted for ``ctx.phase``."""
        all_map = self.build_all_tools(ctx)
        return [all_map[name] for name in ctx.permitted_tool_names() if name in all_map]

    async def execute_tool_call(
        self,
        ctx: ToolExecutionContext,
        *,
        tool_name: str,
        raw_args: Any,
        tool_call_id: str,
    ) -> tuple[str, ToolCallRecord]:
        """Validate permissions and schema, guard duplicates, run tool, and emit trace."""
        started = time.perf_counter()
        sanitized_args = _sanitize_args(raw_args)

        if not ctx.is_tool_permitted(tool_name):
            elapsed = (time.perf_counter() - started) * 1000.0
            err = {
                "error": "TOOL_NOT_PERMITTED",
                "message": (
                    f"Tool '{tool_name}' is unknown or forbidden in phase '{ctx.phase.value}'."
                ),
            }
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=err["message"],
                duration_ms=elapsed,
                error_code="TOOL_NOT_PERMITTED",
            )

        tools_map = self.build_all_tools(ctx)
        tool = tools_map.get(tool_name)
        if tool is None:
            elapsed = (time.perf_counter() - started) * 1000.0
            err = {"error": "UNKNOWN_TOOL", "message": f"Tool '{tool_name}' is not registered."}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=err["message"],
                duration_ms=elapsed,
                error_code="UNKNOWN_TOOL",
            )

        if not isinstance(raw_args, dict):
            elapsed = (time.perf_counter() - started) * 1000.0
            err = {"error": "INVALID_TOOL_ARGS", "message": "Tool arguments must be a JSON object."}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=err["message"],
                duration_ms=elapsed,
                error_code="INVALID_TOOL_ARGS",
            )

        try:
            if isinstance(tool.args_schema, type) and issubclass(tool.args_schema, BaseModel):
                validated_model = tool.args_schema.model_validate(raw_args)
                validated_dict = validated_model.model_dump()
            else:
                validated_dict = dict(raw_args)
        except ValidationError as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            msg = sanitize_error_text(str(exc))[:300]
            err = {"error": "INVALID_TOOL_ARGS", "message": msg}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=msg,
                duration_ms=elapsed,
                error_code="INVALID_TOOL_ARGS",
            )

        sig = ctx.make_call_signature(tool_name, validated_dict)
        if sig in ctx.seen_call_signatures:
            elapsed = (time.perf_counter() - started) * 1000.0
            cached_out = ctx.seen_call_signatures[sig]
            return cached_out, ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="duplicate_skipped",
                sanitized_args=sanitized_args,
                output_summary="Duplicate identical tool call skipped; cached result returned.",
                duration_ms=elapsed,
            )

        try:
            raw_result = await tool.ainvoke(validated_dict)
            bounded = _bound_output(str(raw_result))
            ctx.seen_call_signatures[sig] = bounded

            candidate_id: str | None = None
            evidence_id: str | None = None
            try:
                parsed = json.loads(bounded)
                if isinstance(parsed, dict):
                    candidate_id = parsed.get("candidateId")
                    evidence_id = parsed.get("evidenceId") or (
                        parsed.get("verification", {}) or {}
                    ).get("evidenceId")
            except json.JSONDecodeError:
                pass

            elapsed = (time.perf_counter() - started) * 1000.0
            return bounded, ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="ok",
                sanitized_args=sanitized_args,
                output_summary=bounded[:300],
                candidate_id=candidate_id,
                evidence_id=evidence_id,
                duration_ms=elapsed,
            )
        except PermissionError as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            msg = sanitize_error_text(str(exc))
            err = {"error": "TOOL_NOT_PERMITTED", "message": msg}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=msg,
                duration_ms=elapsed,
                error_code="TOOL_NOT_PERMITTED",
            )
        except ValueError as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            msg = sanitize_error_text(str(exc))
            err = {"error": "TOOL_VALIDATION_ERROR", "message": msg}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="rejected",
                sanitized_args=sanitized_args,
                output_summary=msg,
                duration_ms=elapsed,
                error_code="TOOL_VALIDATION_ERROR",
            )
        except Exception as exc:
            elapsed = (time.perf_counter() - started) * 1000.0
            msg = f"Tool '{tool_name}' failed: {type(exc).__name__}"
            err = {"error": "TOOL_EXECUTION_ERROR", "message": msg}
            return json.dumps(err), ToolCallRecord(
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                phase=ctx.phase,
                status="error",
                sanitized_args=sanitized_args,
                output_summary=msg,
                duration_ms=elapsed,
                error_code="TOOL_EXECUTION_ERROR",
            )
