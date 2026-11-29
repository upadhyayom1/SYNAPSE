"""Phase 2 (ARGUMENT) prompt builder."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import build_standard_messages, wrap_untrusted_block
from app.schemas.debate import AgentPhaseRequest

ARGUMENT_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
)

_PHASE_INSTRUCTIONS = (
    "You are in the ARGUMENT phase (after proposal barrier).\n"
    "- Present a clear, concise argument explaining the verified strengths AND limitations "
    "of your submitted candidate.\n"
    "- Explicitly distinguish your specialized agent objective from broader mission criteria.\n"
    "- Use `compare_paths` if helpful to contextualize verified metrics, and cite exact "
    "evidenceId values for every factual claim.\n"
    "- Acknowledge trade-offs honestly."
)


def build_argument_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 2 prompt messages grounded in the agent's own verified candidate."""
    own_prop = (
        request.own_proposal.model_dump(by_alias=True)
        if request.own_proposal is not None
        else {"note": "No prior proposal recorded."}
    )
    own_cands = [c.model_dump(by_alias=True) for c in request.own_candidates]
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
