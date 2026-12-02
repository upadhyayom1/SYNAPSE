"""Bounded asynchronous LangChain agent execution runtime."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from pydantic import Field, ValidationError

from app.agents.evidence import EvidenceValidator
from app.agents.ports import AgentRuntime, NavigationPort
from app.agents.provider import (
    LLMProviderClient,
    LLMProviderFactory,
    ModelInvocationResult,
    ProviderError,
    StructuredOutputParseError,
    parse_json_into_schema,
)
from app.core.config import Settings, get_settings
from app.prompts import build_phase_messages
from app.prompts.common import compact_candidate_summary, wrap_untrusted_block
from app.schemas.agent import ExecutionBudget, SafeAgentError, UsageMetrics
from app.schemas.common import DebatePhase, ExecutionStatus, RoboBaseModel, utc_now
from app.schemas.debate import (
    AgentPhaseRequest,
    AgentPhaseResult,
    AgentProposal,
    Argument,
    ArgumentType,
    Claim,
    RequestedAction,
)
from app.schemas.navigation import PathResultAdapter
from app.schemas.trace import AgentExecutionTrace, RejectedClaimRecord, ToolCallRecord
from app.tools.context import ToolExecutionContext
from app.tools.registry import ToolRegistry


class _ProposalFinalization(RoboBaseModel):
    """Structured finalization schema for Phase 1 (PROPOSAL)."""

    no_candidate: bool = False
    candidate_id: str | None = Field(default=None, max_length=128)
    strategy_summary: str = Field(min_length=1, max_length=600)
    justification: str = Field(min_length=1, max_length=1500)
    claims: list[Claim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainty_notes: str = Field(default="", max_length=600)


class _DebateFinalization(RoboBaseModel):
    """Structured finalization schema for ARGUMENT, CHALLENGE, REBUTTAL, and REFINEMENT."""

    argument_type: ArgumentType
    target_agent_id: str | None = Field(default=None, max_length=128)
    target_candidate_id: str | None = Field(default=None, max_length=128)
    response_to_message_id: str | None = Field(default=None, max_length=128)
    summary: str = Field(min_length=1, max_length=1500)
    claims: list[Claim] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    requested_action: RequestedAction = RequestedAction.NONE
    uncertainty_notes: str = Field(default="", max_length=600)
    no_improvement: bool = False
    refined_candidate_id: str | None = Field(default=None, max_length=128)


class BoundedAgentRuntime(AgentRuntime):
    """Reusable bounded async execution runtime for all competing agents and phases."""

    def __init__(
        self,
        *,
        navigation: NavigationPort,
        settings: Settings | None = None,
        provider_factory: LLMProviderFactory | None = None,
        provider_overrides: dict[str, LLMProviderClient] | None = None,
        tool_registry: ToolRegistry | None = None,
        evidence_validator: EvidenceValidator | None = None,
        concurrency_limit: int | None = None,
    ) -> None:
        self._navigation = navigation
        self._settings = settings or get_settings()
        self._provider_factory = provider_factory or LLMProviderFactory(self._settings)
        self._provider_overrides = dict(provider_overrides or {})
        self._tool_registry = tool_registry or ToolRegistry()
        self._evidence_validator = evidence_validator or EvidenceValidator()
        cap = concurrency_limit or self._settings.agent_max_concurrency
        self._semaphore = asyncio.Semaphore(max(1, cap))

    def _resolve_provider_client(self, request: AgentPhaseRequest) -> LLMProviderClient:
        agent_id = request.agent_config.agent_id
        if agent_id in self._provider_overrides:
            return self._provider_overrides[agent_id]
        return self._provider_factory.build_client(request.agent_config.model_profile)

    def _effective_budget(self, requested: ExecutionBudget) -> ExecutionBudget:
        return ExecutionBudget(
            max_model_calls=min(requested.max_model_calls, self._settings.agent_max_model_calls),
            max_tool_calls=min(requested.max_tool_calls, self._settings.agent_max_tool_calls),
            max_tokens=min(requested.max_tokens, self._settings.agent_max_tokens),
            max_repair_attempts=requested.max_repair_attempts,
            deadline_utc=requested.deadline_utc,
        )

    @staticmethod
    def _record_usage(usage: UsageMetrics, res: ModelInvocationResult) -> None:
        usage.model_calls += 1
        usage.actual_provider = res.provider
        usage.actual_model_id = res.model_id
        if res.fallback_used:
            usage.fallback_used = True
            usage.fallback_reason = res.fallback_reason
        if res.input_tokens is not None:
            usage.input_tokens = (usage.input_tokens or 0) + res.input_tokens
        if res.output_tokens is not None:
            usage.output_tokens = (usage.output_tokens or 0) + res.output_tokens
        if res.total_tokens is not None:
            usage.total_tokens = (usage.total_tokens or 0) + res.total_tokens
        elif res.input_tokens is not None or res.output_tokens is not None:
            delta = (res.input_tokens or 0) + (res.output_tokens or 0)
            usage.total_tokens = (usage.total_tokens or 0) + delta

    @staticmethod
    def _is_budget_exceeded(usage: UsageMetrics, budget: ExecutionBudget) -> tuple[bool, str]:
        if usage.total_tokens is not None and usage.total_tokens >= budget.max_tokens:
            return True, f"Token budget exhausted ({usage.total_tokens}/{budget.max_tokens})."
        if budget.deadline_utc is not None and utc_now() >= budget.deadline_utc:
            return True, "Execution deadline exceeded."
        return False, ""

    @staticmethod
    def _build_result(
        *,
        request: AgentPhaseRequest,
        ctx: ToolExecutionContext | None,
        status: ExecutionStatus,
        started_at: Any,
        started_perf: float,
        tool_calls: list[ToolCallRecord],
        usage: UsageMetrics,
        proposal: AgentProposal | None = None,
        argument: Argument | None = None,
        refined_candidate: PathResultAdapter | None = None,
        rejected_claims: list[RejectedClaimRecord] | None = None,
        public_explanation: str = "",
        error: SafeAgentError | None = None,
    ) -> AgentPhaseResult:
        elapsed_ms = (time.perf_counter() - started_perf) * 1000.0
        usage.tool_calls = len(tool_calls)
        usage.latency_ms = elapsed_ms

        cand_ids: list[str] = []
        ev_ids: list[str] = []
        if ctx is not None:
            cand_ids = list(ctx.generated_candidates.keys())
            ev_ids = list(ctx.evidence_store.keys())

        round_req = ctx.round_requests[-1] if (ctx is not None and ctx.round_requests) else None

        trace = AgentExecutionTrace(
            operation_id=request.operation_id,
            session_id=request.session_id,
            agent_id=request.agent_config.agent_id,
            phase=request.phase,
            round_number=request.round_number,
            status=status,
            started_at=started_at,
            completed_at=utc_now(),
            duration_ms=elapsed_ms,
            tool_calls=tool_calls,
            candidate_ids=cand_ids,
            evidence_ids=ev_ids,
            rejected_claims=rejected_claims or [],
            public_explanation=public_explanation[:2000],
            usage=usage,
            error=error,
        )
        return AgentPhaseResult(
            operation_id=request.operation_id,
            session_id=request.session_id,
            agent_id=request.agent_config.agent_id,
            phase=request.phase,
            round_number=request.round_number,
            status=status,
            proposal=proposal,
            argument=argument,
            refined_candidate=refined_candidate,
            round_request=round_req,
            candidate_ids=cand_ids,
            evidence_ids=ev_ids,
            public_explanation=public_explanation[:2000],
            trace=trace,
            usage=usage,
            error=error,
        )

    async def _finalize_structured[TSchema: RoboBaseModel](
        self,
        *,
        client: LLMProviderClient,
        messages: list[BaseMessage],
        last_ai_msg: AIMessage | None,
        schema: type[TSchema],
        usage: UsageMetrics,
        budget: ExecutionBudget,
        deadline_utc: Any,
    ) -> tuple[TSchema | None, SafeAgentError | None, ExecutionStatus | None]:
        """Try inline parse first, then 1 structured call + at most max_repair_attempts."""
        if last_ai_msg is not None and not last_ai_msg.tool_calls:
            raw_inline = str(last_ai_msg.content or "").strip()
            if raw_inline.startswith("{") or raw_inline.startswith("```"):
                try:
                    return parse_json_into_schema(raw_inline, schema), None, None
                except (StructuredOutputParseError, ValidationError):
                    pass

        import json

        field_keys = list(schema.model_json_schema(by_alias=True)["properties"])
        enum_hint = ""
        if schema is _DebateFinalization:
            enum_hint = (
                " Valid argumentType values: ['argument','challenge','rebuttal','concession',"
                "'refinement_note']. Valid requestedAction values: ['none','request_rebuttal',"
                "'request_refinement','request_round','concede']."
            )
        finalize_prompt = HumanMessage(
            content=(
                f"Return ONLY a single valid JSON object matching schema {schema.__name__} "
                f"with keys {json.dumps(field_keys)}.{enum_hint} "
                "Use an empty claims array unless submitting structured claims. "
                "Each claim requires targetCandidateId, environmentRevision, metricName, "
                "statement, and evidenceId. Use claimedValue and unit for numeric claims. "
                "Do not call tools or add hidden reasoning."
            )
        )
        work_msgs = [*messages, finalize_prompt]
        last_parse_err = ""

        for attempt in range(budget.max_repair_attempts + 1):
            exceeded, reason = self._is_budget_exceeded(usage, budget)
            if exceeded:
                return (
                    None,
                    SafeAgentError(code="BUDGET_EXHAUSTED", message=reason, retryable=False),
                    ExecutionStatus.BUDGET_EXHAUSTED,
                )
            if usage.model_calls >= budget.max_model_calls:
                return (
                    None,
                    SafeAgentError(
                        code="BUDGET_EXHAUSTED",
                        message=(
                            f"Model call budget exhausted ({usage.model_calls}/"
                            f"{budget.max_model_calls})."
                        ),
                        retryable=False,
                    ),
                    ExecutionStatus.BUDGET_EXHAUSTED,
                )

            if attempt > 0:
                usage.repair_attempts += 1
                work_msgs = [
                    *work_msgs,
                    HumanMessage(
                        content=(
                            f"Your previous output was invalid for {schema.__name__}: "
                            f"{last_parse_err}. Output valid JSON only."
                        )
                    ),
                ]

            try:
                res = await client.ainvoke_structured(
                    work_msgs,
                    schema,
                    deadline_utc=deadline_utc,
                )
                self._record_usage(usage, res)
                assert isinstance(res.structured_output, schema)
                return res.structured_output, None, None
            except (StructuredOutputParseError, ValidationError) as exc:
                usage.model_calls += 1
                last_parse_err = str(exc)[:250]
            except ProviderError as exc:
                status = (
                    ExecutionStatus.BUDGET_EXHAUSTED
                    if exc.code == "DEADLINE_EXCEEDED"
                    else ExecutionStatus.PROVIDER_ERROR
                )
                return (
                    None,
                    SafeAgentError(code=exc.code, message=exc.message, retryable=exc.retryable),
                    status,
                )

        return (
            None,
            SafeAgentError(
                code="INVALID_STRUCTURED_OUTPUT",
                message=f"Model output failed validation after repair: {last_parse_err}",
                retryable=False,
            ),
            ExecutionStatus.INVALID_OUTPUT,
        )

    async def execute(
        self,
        request: AgentPhaseRequest,
        *,
        cancel_check: Callable[[], bool] | None = None,
    ) -> AgentPhaseResult:
        """Execute one bounded debate phase for a single configured agent."""
        started_at = utc_now()
        started_perf = time.perf_counter()
        usage = UsageMetrics()
        tool_records: list[ToolCallRecord] = []

        if request.cancelled or (cancel_check is not None and cancel_check()):
            return self._build_result(
                request=request,
                ctx=None,
                status=ExecutionStatus.CANCELLED,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                public_explanation="Execution cancelled before start.",
                error=SafeAgentError(
                    code="CANCELLED",
                    message="Agent invocation was cancelled.",
                    phase=request.phase,
                ),
            )

        budget = self._effective_budget(request.budget)

        async with self._semaphore:
            try:
                client = self._resolve_provider_client(request)
            except ProviderError as exc:
                return self._build_result(
                    request=request,
                    ctx=None,
                    status=ExecutionStatus.PROVIDER_ERROR,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    error=SafeAgentError(
                        code=exc.code,
                        message=exc.message,
                        retryable=exc.retryable,
                        phase=request.phase,
                    ),
                )

            ctx = ToolExecutionContext.from_request(request, navigation=self._navigation)
            messages = build_phase_messages(request)
            if client.supports_strict_groq_output and request.phase in {
                DebatePhase.ARGUMENT, DebatePhase.CHALLENGE, DebatePhase.REBUTTAL,
            }:
                # The barrier already distributed verified data. A single structured
                # turn avoids redundant read-only tool calls and a second completion.
                snapshots = {
                    candidate.candidate_id: candidate
                    for candidate in (*request.own_candidates, *request.public_candidates)
                }
                messages.append(HumanMessage(content=(
                    "Use the verified route summaries below. "
                    "Request a rebuttal or further round through requestedAction. "
                    "If there are no incoming challenges in REBUTTAL, compare your route "
                    "with a named competitor, set targetCandidateId to that route, and "
                    "cite verified evidence for the comparison. "
                    "If there are challenges, address one directly.\n"
                    + "\n".join(
                        wrap_untrusted_block(
                            "verified_route", compact_candidate_summary(candidate)
                        )
                        for candidate in snapshots.values()
                    )
                )))
                return await self._finalize_debate_phase(
                    request=request,
                    ctx=ctx,
                    client=client,
                    messages=messages,
                    last_ai_msg=None,
                    usage=usage,
                    budget=budget,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_records=tool_records,
                )

            permitted_tools = self._tool_registry.get_tools_for_phase(ctx)
            last_ai_msg: AIMessage | None = None

            # Step A: Bounded tool-execution loop
            while True:
                if request.cancelled or (cancel_check is not None and cancel_check()):
                    return self._build_result(
                        request=request,
                        ctx=ctx,
                        status=ExecutionStatus.CANCELLED,
                        started_at=started_at,
                        started_perf=started_perf,
                        tool_calls=tool_records,
                        usage=usage,
                        public_explanation="Execution cancelled during phase loop.",
                        error=SafeAgentError(
                            code="CANCELLED",
                            message="Agent invocation was cancelled.",
                            phase=request.phase,
                        ),
                    )

                exceeded, reason = self._is_budget_exceeded(usage, budget)
                if exceeded:
                    return self._build_result(
                        request=request,
                        ctx=ctx,
                        status=ExecutionStatus.BUDGET_EXHAUSTED,
                        started_at=started_at,
                        started_perf=started_perf,
                        tool_calls=tool_records,
                        usage=usage,
                        error=SafeAgentError(
                            code="BUDGET_EXHAUSTED",
                            message=reason,
                            phase=request.phase,
                        ),
                    )

                if usage.model_calls >= budget.max_model_calls:
                    return self._build_result(
                        request=request,
                        ctx=ctx,
                        status=ExecutionStatus.BUDGET_EXHAUSTED,
                        started_at=started_at,
                        started_perf=started_perf,
                        tool_calls=tool_records,
                        usage=usage,
                        error=SafeAgentError(
                            code="BUDGET_EXHAUSTED",
                            message=(
                                f"Model call budget exhausted ({usage.model_calls}/"
                                f"{budget.max_model_calls})."
                            ),
                            phase=request.phase,
                        ),
                    )

                try:
                    chat_res = await client.ainvoke_chat(
                        messages,
                        tools=permitted_tools,
                        deadline_utc=budget.deadline_utc,
                    )
                except ProviderError as exc:
                    status = (
                        ExecutionStatus.BUDGET_EXHAUSTED
                        if exc.code == "DEADLINE_EXCEEDED"
                        else ExecutionStatus.PROVIDER_ERROR
                    )
                    return self._build_result(
                        request=request,
                        ctx=ctx,
                        status=status,
                        started_at=started_at,
                        started_perf=started_perf,
                        tool_calls=tool_records,
                        usage=usage,
                        error=SafeAgentError(
                            code=exc.code,
                            message=exc.message,
                            retryable=exc.retryable,
                            phase=request.phase,
                        ),
                    )

                self._record_usage(usage, chat_res)
                assert chat_res.message is not None
                last_ai_msg = chat_res.message
                messages.append(last_ai_msg)

                if not last_ai_msg.tool_calls:
                    break

                for tc in last_ai_msg.tool_calls:
                    if len(tool_records) >= budget.max_tool_calls:
                        return self._build_result(
                            request=request,
                            ctx=ctx,
                            status=ExecutionStatus.BUDGET_EXHAUSTED,
                            started_at=started_at,
                            started_perf=started_perf,
                            tool_calls=tool_records,
                            usage=usage,
                            error=SafeAgentError(
                                code="TOOL_BUDGET_EXHAUSTED",
                                message=(
                                    f"Tool call budget exhausted ({len(tool_records)}/"
                                    f"{budget.max_tool_calls})."
                                ),
                                phase=request.phase,
                            ),
                        )

                    tc_name = str(tc.get("name", ""))
                    tc_args = tc.get("args", {})
                    tc_id = str(tc.get("id") or f"tc_{len(tool_records) + 1}")
                    tool_out, rec = await self._tool_registry.execute_tool_call(
                        ctx,
                        tool_name=tc_name,
                        raw_args=tc_args,
                        tool_call_id=tc_id,
                    )
                    tool_records.append(rec)
                    messages.append(ToolMessage(content=tool_out, tool_call_id=tc_id))

                if request.phase == DebatePhase.PROPOSAL and ctx.submitted_proposal is not None:
                    # Tool-submitted proposals are complete; exit Step A immediately instead
                    # of spending another model turn only for Step B to skip finalization.
                    break

            # Step B: Structured finalization (phase-specific handling)
            if request.phase == DebatePhase.PROPOSAL:
                return await self._finalize_proposal(
                    request=request,
                    ctx=ctx,
                    client=client,
                    messages=messages,
                    last_ai_msg=last_ai_msg,
                    usage=usage,
                    budget=budget,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_records=tool_records,
                )

            return await self._finalize_debate_phase(
                request=request,
                ctx=ctx,
                client=client,
                messages=messages,
                last_ai_msg=last_ai_msg,
                usage=usage,
                budget=budget,
                started_at=started_at,
                started_perf=started_perf,
                tool_records=tool_records,
            )

    async def _finalize_proposal(
        self,
        *,
        request: AgentPhaseRequest,
        ctx: ToolExecutionContext,
        client: LLMProviderClient,
        messages: list[BaseMessage],
        last_ai_msg: AIMessage | None,
        usage: UsageMetrics,
        budget: ExecutionBudget,
        started_at: Any,
        started_perf: float,
        tool_records: list[ToolCallRecord],
    ) -> AgentPhaseResult:
        # If submit_proposal tool already created a verified AgentProposal, return it directly
        # instead of spending an extra remote LLM call unless inline JSON provided extra claims.
        if ctx.submitted_proposal is not None:
            raw_inline = (
                str(last_ai_msg.content or "").strip()
                if last_ai_msg and not last_ai_msg.tool_calls
                else ""
            )
            if not (raw_inline.startswith("{") or raw_inline.startswith("```")):
                prop = ctx.submitted_proposal
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.SUCCESS,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    proposal=prop,
                    public_explanation=prop.strategy_summary,
                )

        draft, err, fail_status = await self._finalize_structured(
            client=client,
            messages=messages,
            last_ai_msg=last_ai_msg,
            schema=_ProposalFinalization,
            usage=usage,
            budget=budget,
            deadline_utc=budget.deadline_utc,
        )

        # Fallback if model already called submit_proposal cleanly but ran out of budget for a
        # redundant finalization call
        if draft is None and ctx.submitted_proposal is not None and fail_status is None:
            prop = ctx.submitted_proposal
            return self._build_result(
                request=request,
                ctx=ctx,
                status=ExecutionStatus.SUCCESS,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                proposal=prop,
                public_explanation=prop.strategy_summary,
            )

        if draft is None:
            # If planner actually proved no valid route exists and no candidate succeeded
            valid_cands = [
                c
                for c in ctx.generated_candidates.values()
                if c.verification is not None and c.verification.valid and c.path is not None
            ]
            if (
                not valid_cands
                and ctx.generated_candidates
                and fail_status != ExecutionStatus.INVALID_OUTPUT
            ):
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.NO_CANDIDATE,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    public_explanation="No feasible navigation candidate found.",
                    error=err,
                )
            assert fail_status is not None
            return self._build_result(
                request=request,
                ctx=ctx,
                status=fail_status,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                error=err,
            )

        if draft.no_candidate or draft.candidate_id is None:
            valid_cands = [
                c
                for c in ctx.generated_candidates.values()
                if c.verification is not None and c.verification.valid and c.path is not None
            ]
            if not valid_cands:
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.NO_CANDIDATE,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    public_explanation=draft.strategy_summary,
                )

        chosen_id = draft.candidate_id or (
            ctx.submitted_proposal.candidate_id if ctx.submitted_proposal else None
        )
        cand = ctx.generated_candidates.get(chosen_id) if chosen_id else None
        if cand is None or cand.agent_id != ctx.agent_id:
            return self._build_result(
                request=request,
                ctx=ctx,
                status=ExecutionStatus.INVALID_OUTPUT,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                error=SafeAgentError(
                    code="UNVERIFIED_CANDIDATE_ID",
                    message=(
                        f"Proposal referenced unknown or unowned candidateId '{chosen_id}'."
                    ),
                    phase=request.phase,
                ),
            )

        if cand.verification is None or not cand.verification.valid or cand.path is None:
            return self._build_result(
                request=request,
                ctx=ctx,
                status=ExecutionStatus.NO_CANDIDATE,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                public_explanation=draft.justification,
            )

        raw_ev_ids = list(
            dict.fromkeys([cand.verification.evidence_id, *draft.evidence_ids])
        )
        validation = self._evidence_validator.validate_claims_and_evidence(
            claims=draft.claims,
            evidence_ids=raw_ev_ids,
            ctx=ctx,
        )
        proposal = AgentProposal(
            session_id=request.session_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_name,
            objective=request.agent_config.objective,
            candidate_id=cand.candidate_id,
            revision=cand.revision,
            parent_candidate_id=cand.parent_candidate_id,
            environment_revision=request.environment_revision,
            algorithm=cand.algorithm,
            strategy_summary=draft.strategy_summary,
            justification=draft.justification,
            claims=validation.claims,
            evidence_ids=validation.valid_evidence_ids,
            uncertainty_notes=draft.uncertainty_notes,
        )
        return self._build_result(
            request=request,
            ctx=ctx,
            status=ExecutionStatus.SUCCESS,
            started_at=started_at,
            started_perf=started_perf,
            tool_calls=tool_records,
            usage=usage,
            proposal=proposal,
            rejected_claims=validation.rejected_claims,
            public_explanation=proposal.strategy_summary,
        )

    async def _finalize_debate_phase(
        self,
        *,
        request: AgentPhaseRequest,
        ctx: ToolExecutionContext,
        client: LLMProviderClient,
        messages: list[BaseMessage],
        last_ai_msg: AIMessage | None,
        usage: UsageMetrics,
        budget: ExecutionBudget,
        started_at: Any,
        started_perf: float,
        tool_records: list[ToolCallRecord],
    ) -> AgentPhaseResult:
        draft, err, fail_status = await self._finalize_structured(
            client=client,
            messages=messages,
            last_ai_msg=last_ai_msg,
            schema=_DebateFinalization,
            usage=usage,
            budget=budget,
            deadline_utc=budget.deadline_utc,
        )
        if draft is None:
            assert fail_status is not None
            return self._build_result(
                request=request,
                ctx=ctx,
                status=fail_status,
                started_at=started_at,
                started_perf=started_perf,
                tool_calls=tool_records,
                usage=usage,
                error=err,
            )

        refined_cand: PathResultAdapter | None = None
        if (
            request.phase == DebatePhase.REFINEMENT
            and not draft.no_improvement
            and draft.refined_candidate_id
        ):
            cand = ctx.generated_candidates.get(draft.refined_candidate_id)
            if cand is None or cand.agent_id != ctx.agent_id:
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.INVALID_OUTPUT,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    error=SafeAgentError(
                        code="UNVERIFIED_REFINEMENT_ID",
                        message=(
                            f"Refinement referenced unknown candidateId "
                            f"'{draft.refined_candidate_id}'."
                        ),
                        phase=request.phase,
                    ),
                )
            if cand.verification is not None and cand.verification.valid and cand.path:
                if (
                    cand.parent_candidate_id is None
                    and request.own_candidates
                    and cand.candidate_id != request.own_candidates[0].candidate_id
                ):
                    cand = cand.model_copy(
                        update={"parent_candidate_id": request.own_candidates[0].candidate_id}
                    )
                refined_cand = cand

        target_candidate_id = draft.target_candidate_id
        target_agent_id = draft.target_agent_id
        response_to_id = draft.response_to_message_id

        if request.phase == DebatePhase.ARGUMENT and target_candidate_id is None:
            if request.own_proposal is not None:
                target_candidate_id = request.own_proposal.candidate_id
            elif request.own_candidates:
                target_candidate_id = request.own_candidates[0].candidate_id

        if request.phase == DebatePhase.CHALLENGE:
            if target_candidate_id is not None and (
                ctx.get_visible_candidate(target_candidate_id) is None
            ):
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.INVALID_OUTPUT,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    error=SafeAgentError(
                        code="UNKNOWN_TARGET_CANDIDATE",
                        message=(
                            f"Challenge targeted unknown candidateId '{target_candidate_id}'."
                        ),
                        phase=request.phase,
                    ),
                )
            if (
                target_agent_id is not None
                and target_agent_id != ctx.agent_id
                and target_agent_id not in ctx.known_public_proposals
            ):
                return self._build_result(
                    request=request,
                    ctx=ctx,
                    status=ExecutionStatus.INVALID_OUTPUT,
                    started_at=started_at,
                    started_perf=started_perf,
                    tool_calls=tool_records,
                    usage=usage,
                    error=SafeAgentError(
                        code="UNKNOWN_TARGET_AGENT",
                        message=f"Challenge targeted unknown agentId '{target_agent_id}'.",
                        phase=request.phase,
                    ),
                )

        if request.phase == DebatePhase.REBUTTAL and request.incoming_challenges:
            incoming_ids = {c.message_id: c for c in request.incoming_challenges}
            if response_to_id is not None:
                if response_to_id not in incoming_ids:
                    return self._build_result(
                        request=request,
                        ctx=ctx,
                        status=ExecutionStatus.INVALID_OUTPUT,
                        started_at=started_at,
                        started_perf=started_perf,
                        tool_calls=tool_records,
                        usage=usage,
                        error=SafeAgentError(
                            code="INVALID_REBUTTAL_TARGET",
                            message=(
                                f"Rebuttal responseToMessageId '{response_to_id}' does not "
                                "match any incoming challenge."
                            ),
                            phase=request.phase,
                        ),
                    )
            elif len(request.incoming_challenges) == 1:
                only = request.incoming_challenges[0]
                response_to_id = only.message_id
                target_agent_id = target_agent_id or only.speaker_id

        validation = self._evidence_validator.validate_claims_and_evidence(
            claims=draft.claims,
            evidence_ids=draft.evidence_ids,
            ctx=ctx,
        )
        argument = Argument(
            session_id=request.session_id,
            round_number=max(1, request.round_number),
            phase=request.phase,
            speaker_id=ctx.agent_id,
            speaker_name=ctx.agent_name,
            argument_type=draft.argument_type,
            target_agent_id=target_agent_id,
            target_candidate_id=target_candidate_id,
            response_to_message_id=response_to_id,
            summary=draft.summary,
            claims=validation.claims,
            evidence_ids=validation.valid_evidence_ids,
            requested_action=draft.requested_action,
            uncertainty_notes=draft.uncertainty_notes,
        )
        return self._build_result(
            request=request,
            ctx=ctx,
            status=ExecutionStatus.SUCCESS,
            started_at=started_at,
            started_perf=started_perf,
            tool_calls=tool_records,
            usage=usage,
            argument=argument,
            refined_candidate=refined_cand,
            rejected_claims=validation.rejected_claims,
            public_explanation=argument.summary,
        )
