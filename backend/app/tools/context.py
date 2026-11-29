"""Trusted server-side execution scope for phase-scoped LangChain tools."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.agents.ports import NavigationPort
from app.prompts import PHASE_PERMITTED_TOOLS
from app.schemas.agent import AgentConfig
from app.schemas.common import DebatePhase, GridPoint, ObjectiveType
from app.schemas.debate import AgentPhaseRequest, AgentProposal, RoundRequest
from app.schemas.navigation import (
    EnvironmentSummary,
    MissionConstraints,
    PathResultAdapter,
    VerificationResultAdapter,
)


def build_eval_cache_key(
    environment_revision: int,
    points: list[GridPoint],
    objective: ObjectiveType,
) -> str:
    """Build deterministic cache key for path verification reuse."""
    raw = json.dumps([[p.row, p.col] for p in points], separators=(",", ":"))
    path_digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    return f"{environment_revision}:{path_digest}:{objective.value}"


@dataclass
class ToolExecutionContext:
    """Server-bound context preventing LLM spoofing of session, agent, or revision."""

    operation_id: str
    session_id: str
    agent_id: str
    agent_name: str
    phase: DebatePhase
    round_number: int
    environment_revision: int
    agent_config: AgentConfig
    navigation: NavigationPort
    environment_summary: EnvironmentSummary | None = None
    mission_constraints: MissionConstraints | None = None
    generated_candidates: dict[str, PathResultAdapter] = field(default_factory=dict)
    known_public_candidates: dict[str, PathResultAdapter] = field(default_factory=dict)
    known_public_proposals: dict[str, AgentProposal] = field(default_factory=dict)
    evidence_store: dict[str, VerificationResultAdapter] = field(default_factory=dict)
    submitted_proposal: AgentProposal | None = None
    rebuttal_requests: list[dict[str, Any]] = field(default_factory=list)
    round_requests: list[RoundRequest] = field(default_factory=list)
    seen_call_signatures: dict[str, str] = field(default_factory=dict)
    eval_cache: dict[str, VerificationResultAdapter] = field(default_factory=dict)

    @classmethod
    def from_request(
        cls,
        request: AgentPhaseRequest,
        *,
        navigation: NavigationPort,
    ) -> ToolExecutionContext:
        """Build a strictly isolated execution context from a validated AgentPhaseRequest."""
        own_cands = {
            c.candidate_id: c
            for c in request.own_candidates
            if c.agent_id == request.agent_config.agent_id
            and c.environment_revision == request.environment_revision
        }

        evidence_store: dict[str, VerificationResultAdapter] = {
            ev_id: ev
            for ev_id, ev in request.evidence_catalog.items()
            if ev.environment_revision == request.environment_revision
        }
        eval_cache: dict[str, VerificationResultAdapter] = {}
        for cand in own_cands.values():
            if (
                cand.verification is not None
                and cand.verification.environment_revision == request.environment_revision
            ):
                evidence_store[cand.verification.evidence_id] = cand.verification
                if cand.path:
                    eval_cache[
                        build_eval_cache_key(
                            cand.environment_revision, cand.path, cand.objective
                        )
                    ] = cand.verification

        # Proposal barrier enforcement in code: never expose competitor data during PROPOSAL.
        public_cands: dict[str, PathResultAdapter] = {}
        public_props: dict[str, AgentProposal] = {}
        if request.phase != DebatePhase.PROPOSAL:
            for cand in request.public_candidates:
                if cand.environment_revision == request.environment_revision:
                    public_cands[cand.candidate_id] = cand
                    if (
                        cand.verification is not None
                        and cand.verification.environment_revision == request.environment_revision
                    ):
                        evidence_store[cand.verification.evidence_id] = cand.verification
                        if cand.path:
                            eval_cache[
                                build_eval_cache_key(
                                    cand.environment_revision, cand.path, cand.objective
                                )
                            ] = cand.verification
            for prop in request.public_proposals:
                if (
                    prop.session_id == request.session_id
                    and prop.environment_revision == request.environment_revision
                ):
                    public_props[prop.agent_id] = prop

        return cls(
            operation_id=request.operation_id,
            session_id=request.session_id,
            agent_id=request.agent_config.agent_id,
            agent_name=request.agent_config.name,
            phase=request.phase,
            round_number=request.round_number,
            environment_revision=request.environment_revision,
            agent_config=request.agent_config,
            navigation=navigation,
            environment_summary=request.environment_summary,
            mission_constraints=request.mission_constraints,
            generated_candidates=own_cands,
            known_public_candidates=public_cands,
            known_public_proposals=public_props,
            evidence_store=evidence_store,
            submitted_proposal=request.own_proposal,
            eval_cache=eval_cache,
        )

    def permitted_tool_names(self) -> tuple[str, ...]:
        """Return exact tool names allowed for the active debate phase."""
        return PHASE_PERMITTED_TOOLS[self.phase]

    def is_tool_permitted(self, tool_name: str) -> bool:
        """Check whether *tool_name* is permitted in the active debate phase."""
        return tool_name in self.permitted_tool_names()

    def next_candidate_revision(self) -> int:
        """Compute the next monotonically increasing revision number for own candidates."""
        if not self.generated_candidates:
            return 1
        return max(c.revision for c in self.generated_candidates.values()) + 1

    def get_visible_candidate(self, candidate_id: str) -> PathResultAdapter | None:
        """Return a candidate visible in the current phase and environment revision."""
        if candidate_id in self.generated_candidates:
            return self.generated_candidates[candidate_id]
        if self.phase != DebatePhase.PROPOSAL and candidate_id in self.known_public_candidates:
            return self.known_public_candidates[candidate_id]
        return None

    def make_call_signature(self, tool_name: str, validated_args: dict[str, Any]) -> str:
        """Create a deterministic signature for duplicate tool-call protection."""
        canonical = json.dumps(
            {"tool": tool_name, "args": validated_args},
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
