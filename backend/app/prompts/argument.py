"""Phase 2 (ARGUMENT) prompt builder."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import (
    DEBATE_JSON_FINALIZATION_HINT,
    build_standard_messages,
    compact_candidate_summary,
    wrap_untrusted_block,
)
from app.schemas.debate import AgentPhaseRequest

ARGUMENT_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
)

_PHASE_INSTRUCTIONS = (
    "You are in the ARGUMENT phase (after proposal barrier).\n"
    "- Your candidate metrics and evidenceId are already provided below (skip redundant "
    "`get_environment`/`get_constraints` calls unless missing).\n"
    "- Present a clear, concise argument explaining the verified strengths AND limitations "
    "of your submitted candidate and distinguishing your specialized objective.\n"
    "- Cite exact evidenceId values for every factual claim and acknowledge trade-offs honestly.\n"
    + DEBATE_JSON_FINALIZATION_HINT
)


def build_argument_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 2 prompt messages grounded in the agent's own verified candidate."""
    own_prop = (
        request.own_proposal.model_dump(by_alias=True)
        if request.own_proposal is not None
        else {"note": "No prior proposal recorded."}
    )
    own_cands = [compact_candidate_summary(c) for c in request.own_candidates]
    user_payload = (
        f"Session: {request.session_id} | Round: {request.round_number} | "
        f"Environment Revision: {request.environment_revision}\n"
        "Your Submitted Proposal:\n"
        + wrap_untrusted_block("own_proposal", own_prop)
        + "\nYour Verified Candidates:\n"
        + wrap_untrusted_block("own_candidates", own_cands)
        + "\nProduce a structured, evidence-linked argument for your solution."
    )
    return build_standard_messages(
        request,
        permitted_tools=ARGUMENT_PERMITTED_TOOLS,
        phase_instructions=_PHASE_INSTRUCTIONS,
        user_payload=user_payload,
    )
