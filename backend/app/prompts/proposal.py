"""Phase 1 (PROPOSAL) prompt builder with strict cross-agent isolation."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import build_standard_messages, wrap_untrusted_block
from app.schemas.debate import AgentPhaseRequest

PROPOSAL_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "generate_path",
    "submit_proposal",
)

_PHASE_INSTRUCTIONS = (
    "You are in the independent PROPOSAL phase before the proposal barrier.\n"
    "- The grid summary and Mandatory Mission Constraints are already provided above. Start "
    "IMMEDIATELY on your first turn by calling `generate_path` ONCE with your default planner "
    "(do NOT call `get_environment` or `get_constraints` unless required details are missing).\n"
    "- As soon as `generate_path` returns a valid verified candidateId and evidenceId, call "
    "`submit_proposal` ONCE with those exact IDs and metrics.\n"
    "- Do NOT attempt to read competing proposals (blocked before barrier).\n"
    "- If `generate_path` reports infeasible or search_limit, do NOT fabricate a route; reply in "
    "plain text explaining the verified failure reason."
)


def build_proposal_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 1 prompt messages without any competing-agent context."""
    env_data = (
        request.environment_summary.model_dump(by_alias=True)
        if request.environment_summary is not None
        else {"environmentRevision": request.environment_revision, "note": "Call get_environment."}
    )
    # Strict isolation: public_proposals, public_candidates, incoming_challenges are NEVER included.
    user_payload = (
        f"Session: {request.session_id} | Environment Revision: {request.environment_revision}\n"
        "Initial Environment Snapshot:\n"
        + wrap_untrusted_block("environment_summary", env_data)
        + "\nGenerate and verify your independent navigation proposal now."
    )
    return build_standard_messages(
        request,
        permitted_tools=PROPOSAL_PERMITTED_TOOLS,
        phase_instructions=_PHASE_INSTRUCTIONS,
        user_payload=user_payload,
    )
