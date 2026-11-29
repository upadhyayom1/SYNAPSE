"""Debate action tools: get_agent_proposal, submit_proposal, request_rebuttal, request_round."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DebatePhase
from app.schemas.debate import AgentProposal, RoundRequest
from app.tools.context import ToolExecutionContext


class _GetAgentProposalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_agent_id: str = Field(
        min_length=1,
        max_length=128,
        description="Public agentId whose submitted proposal should be inspected.",
    )


class _SubmitProposalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: str = Field(min_length=1, max_length=128)
    strategy_summary: str = Field(min_length=1, max_length=600)
    justification: str = Field(min_length=1, max_length=1500)
    evidence_ids: list[str] = Field(min_length=1, max_length=16)
    uncertainty_notes: str = Field(default="", max_length=600)


class _RequestRebuttalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_agent_id: str = Field(min_length=1, max_length=128)
    target_candidate_id: str = Field(min_length=1, max_length=128)
    claim: str = Field(min_length=1, max_length=600)
    evidence_ids: list[str] = Field(min_length=1, max_length=16)


class _RequestRoundInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=600)
    target_candidate_id: str = Field(min_length=1, max_length=128)
    evidence_ids: list[str] = Field(min_length=1, max_length=16)


def _validate_evidence_ids(ctx: ToolExecutionContext, evidence_ids: list[str]) -> list[str]:
    for ev_id in evidence_ids:
        ev = ctx.evidence_store.get(ev_id)
        if ev is None:
            raise ValueError(f"Unknown or out-of-scope evidenceId '{ev_id}'.")
        if ev.environment_revision != ctx.environment_revision:
            raise ValueError(f"Stale evidenceId '{ev_id}' for revision {ctx.environment_revision}.")
    return list(dict.fromkeys(evidence_ids))


def build_debate_tools(ctx: ToolExecutionContext) -> list[StructuredTool]:
    """Build phase-governed debate tools bound to trusted *ctx*."""

    async def _get_agent_proposal(target_agent_id: str) -> str:
        if ctx.phase == DebatePhase.PROPOSAL:
            raise PermissionError(
                "get_agent_proposal is forbidden during PROPOSAL before the barrier."
            )
        prop = ctx.known_public_proposals.get(target_agent_id)
        if prop is None:
            raise ValueError(
                f"Public proposal for agent '{target_agent_id}' not found in current session."
            )
        cand = ctx.get_visible_candidate(prop.candidate_id)
        payload: dict[str, Any] = {
            "proposal": prop.model_dump(by_alias=True),
            "verification": (
                cand.verification.model_dump(by_alias=True)
                if cand is not None and cand.verification is not None
                else None
            ),
        }
        return json.dumps(payload, separators=(",", ":"))

    async def _submit_proposal(
        candidate_id: str,
        strategy_summary: str,
        justification: str,
        evidence_ids: list[str],
        uncertainty_notes: str = "",
    ) -> str:
        if ctx.phase != DebatePhase.PROPOSAL:
            raise PermissionError("submit_proposal is permitted only in the PROPOSAL phase.")

        cand = ctx.generated_candidates.get(candidate_id)
        if cand is None or cand.agent_id != ctx.agent_id:
            raise ValueError(
                f"Cannot submit unowned or unverified candidateId '{candidate_id}'."
            )
        if cand.environment_revision != ctx.environment_revision:
            raise ValueError("Cannot submit candidate from a stale environment revision.")
        if cand.verification is None or not cand.verification.valid or cand.path is None:
            raise ValueError(
                f"Candidate '{candidate_id}' is not a valid feasible route and cannot be submitted."
            )

        clean_ev_ids = _validate_evidence_ids(ctx, evidence_ids)
        if cand.verification.evidence_id not in clean_ev_ids:
            raise ValueError(
                f"Submission must include candidate's evidenceId '{cand.verification.evidence_id}'."
            )

        proposal = AgentProposal(
            session_id=ctx.session_id,
            agent_id=ctx.agent_id,
            agent_name=ctx.agent_name,
            objective=ctx.agent_config.objective,
            candidate_id=cand.candidate_id,
            revision=cand.revision,
            parent_candidate_id=cand.parent_candidate_id,
            environment_revision=ctx.environment_revision,
            algorithm=cand.algorithm,
            strategy_summary=strategy_summary,
            justification=justification,
            evidence_ids=clean_ev_ids,
            uncertainty_notes=uncertainty_notes,
        )
        ctx.submitted_proposal = proposal
        return json.dumps(
            {
                "submitted": True,
                "proposalId": proposal.proposal_id,
                "candidateId": proposal.candidate_id,
                "evidenceIds": proposal.evidence_ids,
            },
            separators=(",", ":"),
        )

    async def _request_rebuttal(
        target_agent_id: str,
        target_candidate_id: str,
        claim: str,
        evidence_ids: list[str],
    ) -> str:
        if ctx.phase != DebatePhase.CHALLENGE:
            raise PermissionError("request_rebuttal is permitted only in the CHALLENGE phase.")
        if target_agent_id == ctx.agent_id:
            raise ValueError("Cannot issue a cross-agent rebuttal request against self.")
        if target_agent_id not in ctx.known_public_proposals:
            raise ValueError(f"Unknown target agent '{target_agent_id}'.")
        if ctx.get_visible_candidate(target_candidate_id) is None:
            raise ValueError(f"Unknown target candidate '{target_candidate_id}'.")

        clean_ev_ids = _validate_evidence_ids(ctx, evidence_ids)
        record = {
            "targetAgentId": target_agent_id,
            "targetCandidateId": target_candidate_id,
            "claim": claim,
            "evidenceIds": clean_ev_ids,
        }
        ctx.rebuttal_requests.append(record)
        return json.dumps({"recorded": True, **record}, separators=(",", ":"))

    async def _request_round(
        reason: str,
        target_candidate_id: str,
        evidence_ids: list[str],
    ) -> str:
        if ctx.phase != DebatePhase.REBUTTAL:
            raise PermissionError("request_round is permitted only in the REBUTTAL phase.")
        if ctx.get_visible_candidate(target_candidate_id) is None:
            raise ValueError(f"Unknown target candidate '{target_candidate_id}'.")

        clean_ev_ids = _validate_evidence_ids(ctx, evidence_ids)
        req = RoundRequest(
            agent_id=ctx.agent_id,
            round_number=max(1, ctx.round_number),
            reason=reason,
            target_candidate_id=target_candidate_id,
            evidence_ids=clean_ev_ids,
        )
        ctx.round_requests.append(req)
        return json.dumps(
            {"recorded": True, "requestId": req.request_id, "roundNumber": req.round_number},
            separators=(",", ":"),
        )

    return [
        StructuredTool.from_function(
            coroutine=_get_agent_proposal,
            name="get_agent_proposal",
            description="Inspect a competing agent's public proposal after the proposal barrier.",
            args_schema=_GetAgentProposalInput,
        ),
        StructuredTool.from_function(
            coroutine=_submit_proposal,
            name="submit_proposal",
            description=(
                "Submit a tool-issued valid candidateId and evidence-linked justification "
                "during the PROPOSAL phase."
            ),
            args_schema=_SubmitProposalInput,
        ),
        StructuredTool.from_function(
            coroutine=_request_rebuttal,
            name="request_rebuttal",
            description=(
                "Issue a structured challenge requiring rebuttal against a competitor candidate."
            ),
            args_schema=_RequestRebuttalInput,
        ),
        StructuredTool.from_function(
            coroutine=_request_round,
            name="request_round",
            description=(
                "Request an additional debate round with specific unresolved evidence; "
                "the outer orchestrator decides whether budget permits."
            ),
            args_schema=_RequestRoundInput,
        ),
    ]
