"""Phase-scoped prompt builders for RoboDebate competing agents."""

from __future__ import annotations

from collections.abc import Callable

from langchain_core.messages import BaseMessage

from app.prompts.argument import ARGUMENT_PERMITTED_TOOLS, build_argument_messages
from app.prompts.challenge import CHALLENGE_PERMITTED_TOOLS, build_challenge_messages
from app.prompts.common import (
    build_common_system_prompt,
    sanitize_untrusted_text,
    wrap_untrusted_block,
)
from app.prompts.proposal import PROPOSAL_PERMITTED_TOOLS, build_proposal_messages
from app.prompts.rebuttal import REBUTTAL_PERMITTED_TOOLS, build_rebuttal_messages
from app.prompts.refinement import REFINEMENT_PERMITTED_TOOLS, build_refinement_messages
from app.schemas.common import DebatePhase
from app.schemas.debate import AgentPhaseRequest

_PHASE_BUILDERS: dict[DebatePhase, Callable[[AgentPhaseRequest], list[BaseMessage]]] = {
    DebatePhase.PROPOSAL: build_proposal_messages,
    DebatePhase.ARGUMENT: build_argument_messages,
    DebatePhase.CHALLENGE: build_challenge_messages,
    DebatePhase.REBUTTAL: build_rebuttal_messages,
    DebatePhase.REFINEMENT: build_refinement_messages,
}

PHASE_PERMITTED_TOOLS: dict[DebatePhase, tuple[str, ...]] = {
    DebatePhase.PROPOSAL: PROPOSAL_PERMITTED_TOOLS,
    DebatePhase.ARGUMENT: ARGUMENT_PERMITTED_TOOLS,
    DebatePhase.CHALLENGE: CHALLENGE_PERMITTED_TOOLS,
    DebatePhase.REBUTTAL: REBUTTAL_PERMITTED_TOOLS,
    DebatePhase.REFINEMENT: REFINEMENT_PERMITTED_TOOLS,
}


def build_phase_messages(request: AgentPhaseRequest) -> list[BaseMessage]:
    """Dispatch and build isolated messages for the requested debate phase."""
    builder = _PHASE_BUILDERS[request.phase]
    return builder(request)


__all__ = [
    "ARGUMENT_PERMITTED_TOOLS",
    "CHALLENGE_PERMITTED_TOOLS",
    "PHASE_PERMITTED_TOOLS",
    "PROPOSAL_PERMITTED_TOOLS",
    "REBUTTAL_PERMITTED_TOOLS",
    "REFINEMENT_PERMITTED_TOOLS",
    "build_argument_messages",
    "build_challenge_messages",
    "build_common_system_prompt",
    "build_phase_messages",
    "build_proposal_messages",
    "build_rebuttal_messages",
    "build_refinement_messages",
    "sanitize_untrusted_text",
    "wrap_untrusted_block",
]
