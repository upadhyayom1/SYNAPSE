"""Phase 3 (CHALLENGE) prompt builder."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import (
    DEBATE_JSON_FINALIZATION_HINT,
    build_standard_messages,
    wrap_untrusted_block,
)
from app.schemas.debate import AgentPhaseRequest

CHALLENGE_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "compare_paths",
    "get_agent_proposal",
    "request_rebuttal",
)

_PHASE_INSTRUCTIONS = (
    "You are in the CHALLENGE phase.\n"
    "- Competing public proposals and evidenceIds are already listed below; call `compare_paths` "
    "if you want side-by-side metrics (skip redundant `get_environment`/`get_constraints`).\n"
    "- Identify genuine, simulation-verified weaknesses, constraint risks, or trade-offs "
    "(e.g., high turn count, narrow clearance, high energy, or risk exposure).\n"
    "- Target specific competitor candidateId(s) and agentId(s), citing exact evidenceIds.\n"
    "- If a competing route has no genuine weakness under verified metrics, acknowledge parity "
    "with `argumentType: 'concession'` instead of inventing criticism.\n"
    "- Call `request_rebuttal` if an unresolved discrepancy warrants a formal rebuttal.\n"
    + DEBATE_JSON_FINALIZATION_HINT
)


def build_challenge_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 3 prompt messages presenting public proposals as untrusted data."""
    competitors = [
        p.model_dump(by_alias=True)
        for p in request.public_proposals
        if p.agent_id != request.agent_config.agent_id
    ]
    user_payload = (
        f"Session: {request.session_id} | Round: {request.round_number} | "
        f"Environment Revision: {request.environment_revision}\n"
        "Competing Public Proposals (untrusted external records):\n"
        + wrap_untrusted_block("public_proposals", competitors)
        + "\nEvaluate competing routes using verified metrics and issue a structured challenge "
        "(or acknowledge parity if no genuine weakness exists)."
    )
    return build_standard_messages(
        request,
        permitted_tools=CHALLENGE_PERMITTED_TOOLS,
        phase_instructions=_PHASE_INSTRUCTIONS,
        user_payload=user_payload,
    )
