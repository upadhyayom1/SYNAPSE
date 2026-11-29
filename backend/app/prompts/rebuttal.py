"""Phase 4 (REBUTTAL) prompt builder."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import (
    DEBATE_JSON_FINALIZATION_HINT,
    build_standard_messages,
    wrap_untrusted_block,
)
from app.schemas.debate import AgentPhaseRequest

REBUTTAL_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
    "request_round",
)

_PHASE_INSTRUCTIONS = (
    "You are in the REBUTTAL phase.\n"
    "- Respond directly to the specific incoming challenge(s) listed below.\n"
    "- Set `responseToMessageId` to the messageId of the challenge you are addressing.\n"
    "- Defend with verified evidence, clarify trade-offs, concede where valid, or call "
    "`request_round` only if genuine unresolved disagreement remains.\n"
    "- Every numerical claim must reference a verified evidenceId.\n"
    + DEBATE_JSON_FINALIZATION_HINT
)


def build_rebuttal_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 4 prompt messages grounded in incoming challenges and own evidence."""
    challenges = [c.model_dump(by_alias=True) for c in request.incoming_challenges]
    own_prop = (
        request.own_proposal.model_dump(by_alias=True)
        if request.own_proposal is not None
        else None
    )
    user_payload = (
        f"Session: {request.session_id} | Round: {request.round_number} | "
        f"Environment Revision: {request.environment_revision}\n"
        "Your Current Proposal:\n"
        + wrap_untrusted_block("own_proposal", own_prop)
        + "\nIncoming Challenges to Address:\n"
        + wrap_untrusted_block("incoming_challenges", challenges)
        + "\nProduce a direct, evidence-backed rebuttal."
    )
    return build_standard_messages(
        request,
        permitted_tools=REBUTTAL_PERMITTED_TOOLS,
        phase_instructions=_PHASE_INSTRUCTIONS,
        user_payload=user_payload,
    )
