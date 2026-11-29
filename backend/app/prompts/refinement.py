"""Phase 5 (REFINEMENT) prompt builder."""

from __future__ import annotations

from langchain_core.messages import BaseMessage

from app.prompts.common import build_standard_messages, wrap_untrusted_block
from app.schemas.debate import AgentPhaseRequest

REFINEMENT_PERMITTED_TOOLS: tuple[str, ...] = (
    "get_environment",
    "get_constraints",
    "generate_path",
    "evaluate_path",
    "compare_paths",
    "get_agent_proposal",
)

_PHASE_INSTRUCTIONS = (
    "You are in the REFINEMENT phase.\n"
    "- Based on verified challenges and your objective, attempt to generate an improved "
    "candidate via `generate_path` (using permitted planner/parameter variations) or verify "
    "a candidate via `evaluate_path`.\n"
    "- Preserve your original candidate; link any revised candidate via `parentCandidateId`.\n"
    "- Compare the revised route against your original candidate using `compare_paths`.\n"
    "- If no verified improvement is possible, state explicitly that no better candidate was "
    "found rather than forcing an inferior or fabricated revision."
)


def build_refinement_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Build Phase 5 prompt messages with prior candidate and feedback context."""
    own_cands = [c.model_dump(by_alias=True) for c in request.own_candidates]
    challenges = [c.model_dump(by_alias=True) for c in request.incoming_challenges]
    user_payload = (
        f"Session: {request.session_id} | Round: {request.round_number} | "
        f"Environment Revision: {request.environment_revision}\n"
        "Your Existing Candidates (preserve parent linkage):\n"
        + wrap_untrusted_block("own_candidates", own_cands)
        + "\nChallenges Motivating Refinement:\n"
        + wrap_untrusted_block("incoming_challenges", challenges)
        + "\nRun permitted navigation tools to test a refinement, or report no improvement."
    )
    return build_standard_messages(
        request,
        permitted_tools=REFINEMENT_PERMITTED_TOOLS,
        phase_instructions=_PHASE_INSTRUCTIONS,
        user_payload=user_payload,
    )
