"""Deterministic AgentRuntime, JudgeModelPort, and EventSink test doubles."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from app.orchestration.ports import JudgeModelCallResult
from app.schemas.agent import (
    AgentErrorInfo,
    AgentPhaseRequest,
    AgentPhaseResult,
    AgentProposal,
    Argument,
    ArgumentType,
    ChallengeRecord,
    DebatePhase,
    ModelProfile,
    PhaseOutcome,
    RefinementRequest,
    RequestedAction,
    ResourceUsage,
    RoundRequest,
    ToolExecutionRecord,
)
from app.schemas.common import new_id, stable_digest
from app.schemas.events import DebateEvent
from app.schemas.evidence import Claim, ClaimRelation
from app.schemas.judge import AlternativeSummary, JudgeRawDecision
from app.schemas.navigation import ObjectiveType, PathOutcome, PathResult, Violation
from tests.fixtures.scenarios import make_path_result


def default_candidate_for_agent(
    req: AgentPhaseRequest,
    *,
    revised: bool = False,
    parent_candidate_id: str | None = None,
    invalid_collision: bool = False,
) -> PathResult:
    """Build deterministic verified PathResult fixtures tailored to agent objectives."""
    aid = req.agent.agent_id
    rev = req.environment.revision

    # Carefully structured trade-offs so changing judge priorities changes the winner
    profiles: dict[ObjectiveType, dict[str, Any]] = {
        ObjectiveType.SHORTEST_PATH: {
            "distance_m": 14.0,
            "turns": 4,
            "travel_time_s": 16.0,
            "energy": 14.8,
            "min_clearance_m": 0.40,
            "compute_ms": 1.8,
            "path": [(5, c) for c in range(2, 17)] + [(5, 17)],
        },
        ObjectiveType.SAFETY: {
            "distance_m": 18.0,
            "turns": 2,
            "travel_time_s": 19.0,
            "energy": 18.4,
            "min_clearance_m": 2.20,
            "compute_ms": 2.6,
            "path": [(5, 2), (4, 2), (4, 9), (4, 12), (5, 12), (5, 17)],
        },
        ObjectiveType.FASTEST_TRAVEL: {
            "distance_m": 16.5,
            "turns": 3,
            "travel_time_s": 18.0,
            "energy": 17.1,
            "min_clearance_m": 0.90,
            "compute_ms": 2.0,
            "path": [(5, 2), (6, 2), (6, 12), (5, 12), (5, 17)],
        },
    }

    base = profiles.get(
        req.agent.objective,
        {
            "distance_m": 16.0,
            "turns": 3,
            "travel_time_s": 17.5,
            "energy": 16.6,
            "min_clearance_m": 1.10,
            "compute_ms": 2.1,
            "path": [(5, 2), (5, 12), (5, 17)],
        },
    )

    if revised:
        # Refined candidate preserves safety while reducing distance & travel time
        base = {
            "distance_m": 14.8,
            "turns": 1,
            "travel_time_s": 15.3,
            "energy": 15.2,
            "min_clearance_m": 1.95,
            "compute_ms": 2.2,
            "path": [(5, 2), (13, 2), (13, 12), (5, 12), (5, 17)],
        }

    cand_id = f"cand_{aid}_v{'2' if revised else '1'}_{req.session_id[-6:]}"
    violations = (
        [
            Violation(
                code="OBSTACLE_COLLISION",
                message="Path segment intersects obstacle cell (5, 9).",
                cell=(5, 9),
                segment_index=4,
                severity="hard",
            )
        ]
        if invalid_collision
        else []
    )
    return make_path_result(
        candidate_id=cand_id,
        agent_id=aid,
        objective=req.agent.objective,
        algorithm=req.agent.default_planner,
        environment_revision=rev,
        revision=2 if revised else 1,
        parent_candidate_id=parent_candidate_id,
        path=base["path"],
        outcome=PathOutcome.FOUND,
        valid=not invalid_collision,
        hard_constraints_satisfied=not invalid_collision,
        violations=violations,
        distance_m=base["distance_m"],
        turns=base["turns"],
        travel_time_s=base["travel_time_s"],
        energy=base["energy"],
        min_clearance_m=base["min_clearance_m"],
        compute_ms=base["compute_ms"],
        objective_cost=base["distance_m"],
    )


@dataclass
class FakeAgentRuntime:
    """Configurable deterministic AgentRuntime test double (strictly for tests & labeled demo)."""

    delay_by_agent_s: dict[str, float] = field(default_factory=dict)
    fail_agents_in_proposal: set[str] = field(default_factory=set)
    timeout_agents_in_proposal: set[str] = field(default_factory=set)
    invalid_collision_agents: set[str] = field(default_factory=set)
    proven_infeasible_agents: set[str] = field(default_factory=set)
    search_limit_agents: set[str] = field(default_factory=set)
    inject_invalid_claim_for_agent: str | None = None
    non_substantive_rebuttal: bool = False
    no_challenges_mode: bool = False
    emit_duplicate_challenges: bool = False
    enable_refinement_for_agent: str | None = "agent_fastest"
    always_request_round: bool = False
    tokens_unavailable: bool = False
    identical_paths: bool = False
    stale_revision_in_proposal: set[str] = field(default_factory=set)
    requests_log: list[AgentPhaseRequest] = field(default_factory=list)
    active_concurrency: int = 0
    max_observed_concurrency: int = 0

    def _usage(self, *, tools: int = 1, model: int = 1) -> ResourceUsage:
        if self.tokens_unavailable:
            return ResourceUsage(
                model_calls=model,
                tool_calls=tools,
                tokens_available=False,
                actual_provider="fixture",
                actual_model_id="deterministic-fixture-v1",
            )
        return ResourceUsage(
            model_calls=model,
            tool_calls=tools,
            input_tokens=120 * model,
            output_tokens=60 * model,
            total_tokens=180 * model,
            tokens_available=True,
            latency_ms=4.0,
            actual_provider="fixture",
            actual_model_id="deterministic-fixture-v1",
        )

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        self.requests_log.append(request)
        self.active_concurrency += 1
        self.max_observed_concurrency = max(self.max_observed_concurrency, self.active_concurrency)
        try:
            delay = self.delay_by_agent_s.get(request.agent.agent_id, 0.002)
            if delay > 0:
                await asyncio.sleep(delay)

            aid = request.agent.agent_id
            rev = (
                request.environment.revision + 99
                if (
                    request.phase == DebatePhase.PROPOSAL and aid in self.stale_revision_in_proposal
                )
                else request.environment.revision
            )

            if request.phase == DebatePhase.PROPOSAL:
                if aid in self.timeout_agents_in_proposal:
                    await asyncio.sleep(request.budget.timeout_s + 0.5)
                if aid in self.fail_agents_in_proposal:
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.PROPOSAL,
                        round=0,
                        outcome=PhaseOutcome.PROVIDER_ERROR,
                        usage=ResourceUsage(model_calls=1, failed_model_calls=1),
                        error=AgentErrorInfo(
                            code="SIMULATED_PROVIDER_FAILURE",
                            message=f"Simulated outage for agent '{aid}'.",
                            retryable=True,
                        ),
                    )
                if aid in self.proven_infeasible_agents:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_infeasible_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent.objective,
                        environment_revision=rev,
                        outcome=PathOutcome.INFEASIBLE,
                        valid=False,
                        reaches_goal=False,
                        hard_constraints_satisfied=False,
                        planner_proof_infeasible=True,
                    )
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.PROPOSAL,
                        round=0,
                        outcome=PhaseOutcome.SUCCESS,
                        proposal=AgentProposal(
                            proposal_id=f"prop_{aid}",
                            agent_id=aid,
                            candidate_id=cand.candidate_id,
                            objective=request.agent.objective,
                            strategy_summary=(
                                "Planner proved route infeasibility under constraints."
                            ),
                            justification="Authoritative planner proved no feasible route exists.",
                            evidence_ids=[cand.verification.evidence_id],
                            infeasible_proven=True,
                            environment_revision=rev,
                        ),
                        new_candidates=[cand],
                        new_evidence=[cand.verification],
                        usage=self._usage(tools=1, model=1),
                    )
                if aid in self.search_limit_agents:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_limit_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent.objective,
                        environment_revision=rev,
                        outcome=PathOutcome.SEARCH_LIMIT,
                        valid=False,
                        reaches_goal=False,
                        hard_constraints_satisfied=False,
                        planner_proof_infeasible=False,
                    )
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.PROPOSAL,
                        round=0,
                        outcome=PhaseOutcome.SUCCESS,
                        proposal=AgentProposal(
                            proposal_id=f"prop_{aid}",
                            agent_id=aid,
                            candidate_id=cand.candidate_id,
                            objective=request.agent.objective,
                            strategy_summary="Planner reached node expansion limit.",
                            justification="Search expansion limit hit before goal.",
                            evidence_ids=[cand.verification.evidence_id],
                            environment_revision=rev,
                        ),
                        new_candidates=[cand],
                        new_evidence=[cand.verification],
                        usage=self._usage(tools=1, model=1),
                    )

                cand = default_candidate_for_agent(
                    request,
                    invalid_collision=(aid in self.invalid_collision_agents),
                )
                if self.identical_paths:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_identical_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent.objective,
                        environment_revision=rev,
                        path=[(5, c) for c in range(2, 18)],
                        distance_m=15.0,
                        turns=0,
                        travel_time_s=15.0,
                        energy=15.0,
                        min_clearance_m=1.0,
                        compute_ms=1.5,
                    )
                elif rev != request.environment.revision:
                    cand = cand.model_copy(
                        update={
                            "environment_revision": rev,
                            "verification": cand.verification.model_copy(
                                update={"environment_revision": rev}
                            ),
                        }
                    )

                return AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=aid,
                    phase=DebatePhase.PROPOSAL,
                    round=0,
                    outcome=PhaseOutcome.SUCCESS,
                    proposal=AgentProposal(
                        proposal_id=f"prop_{aid}_{request.session_id[-6:]}",
                        agent_id=aid,
                        candidate_id=cand.candidate_id,
                        objective=request.agent.objective,
                        strategy_summary=(
                            f"Proposed {request.agent.default_planner.value} route optimizing "
                            f"{request.agent.objective.value}."
                        ),
                        justification=(f"Verified metrics from {cand.verification.evidence_id}."),
                        evidence_ids=[cand.verification.evidence_id],
                        environment_revision=rev,
                    ),
                    new_candidates=[cand],
                    new_evidence=[cand.verification],
                    tool_records=[
                        ToolExecutionRecord(
                            tool_call_id=new_id("tool"),
                            tool_name="generate_path",
                            phase=DebatePhase.PROPOSAL,
                            agent_id=aid,
                            status="success",
                            evidence_id=cand.verification.evidence_id,
                            candidate_id=cand.candidate_id,
                            duration_ms=2.0,
                        )
                    ],
                    usage=self._usage(tools=1, model=1),
                )

            # Locate this agent's latest candidate
            own_cands = [c for c in request.visible_candidates.values() if c.agent_id == aid]
            own_cands.sort(key=lambda c: c.revision)
            own_cand = own_cands[-1] if own_cands else None
            other_cands = [
                c for c in request.visible_candidates.values() if c.agent_id != aid
            ]
            other_scored_cands = [c for c in other_cands if c.verification.metrics is not None]

            if request.phase == DebatePhase.ARGUMENT:
                if own_cand is None or own_cand.verification.metrics is None:
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.ARGUMENT,
                        round=request.round,
                        outcome=PhaseOutcome.SUCCESS,
                        usage=self._usage(tools=0, model=1),
                    )
                claimed_dist = (
                    999.0
                    if self.inject_invalid_claim_for_agent == aid
                    else own_cand.verification.metrics.distance_m
                )
                msg = Argument(
                    message_id=f"msg_arg_r{request.round}_{aid}",
                    round=request.round,
                    phase=DebatePhase.ARGUMENT,
                    speaker_id=aid,
                    type=ArgumentType.ARGUMENT,
                    target_candidate_id=own_cand.candidate_id,
                    summary=(
                        f"{request.agent.name} advocates '{own_cand.candidate_id}' "
                        f"with verified distance {own_cand.verification.metrics.distance_m}m "
                        f"and clearance {own_cand.verification.metrics.min_clearance_m}m."
                    ),
                    claims=[
                        Claim(
                            claim_id=f"clm_arg_r{request.round}_{aid}",
                            candidate_id=own_cand.candidate_id,
                            evidence_id=own_cand.verification.evidence_id,
                            metric_key="distance_m",
                            value=claimed_dist,
                            unit="m",
                            relation=ClaimRelation.EQUALS,
                            explanation="Verified distance from navigation evidence.",
                        )
                    ],
                    evidence_ids=[own_cand.verification.evidence_id],
                    environment_revision=request.environment.revision,
                )
                return AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=aid,
                    phase=DebatePhase.ARGUMENT,
                    round=request.round,
                    outcome=PhaseOutcome.SUCCESS,
                    messages=[msg],
                    usage=self._usage(tools=1, model=1),
                )

            if request.phase == DebatePhase.CHALLENGE:
                if (
                    self.no_challenges_mode
                    or not other_scored_cands
                    or own_cand is None
                    or own_cand.verification.metrics is None
                ):
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.CHALLENGE,
                        round=request.round,
                        outcome=PhaseOutcome.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                    )

                challenges: list[ChallengeRecord] = []
                # In round 1, agent_safety/agent_shortest challenge agent_fastest
                if request.round == 1 or self.emit_duplicate_challenges:
                    target_cand = next(
                        (
                            c
                            for c in other_scored_cands
                            if c.agent_id == (self.enable_refinement_for_agent or "")
                        ),
                        other_scored_cands[0],
                    )
                    if (
                        target_cand.agent_id != aid
                        and target_cand.verification.metrics is not None
                        and (
                            aid in ("agent_safety", "agent_shortest")
                            or self.emit_duplicate_challenges
                        )
                    ):
                        action = (
                            RequestedAction.REFINE
                            if target_cand.agent_id == self.enable_refinement_for_agent
                            and request.round == 1
                            else RequestedAction.DEFEND
                        )
                        ch = ChallengeRecord(
                            challenge_id=f"ch_r{request.round}_{aid}_to_{target_cand.agent_id}",
                            round=request.round,
                            challenger_agent_id=aid,
                            target_agent_id=target_cand.agent_id,
                            target_candidate_id=target_cand.candidate_id,
                            evidence_ids=[
                                own_cand.verification.evidence_id,
                                target_cand.verification.evidence_id,
                            ],
                            claims=[
                                Claim(
                                    claim_id=f"clm_ch_r{request.round}_{aid}",
                                    candidate_id=target_cand.candidate_id,
                                    evidence_id=target_cand.verification.evidence_id,
                                    metric_key="min_clearance_m",
                                    value=target_cand.verification.metrics.min_clearance_m,
                                    unit="m",
                                    relation=ClaimRelation.EQUALS,
                                    explanation=(
                                        "Comparing target clearance against competing routes."
                                    ),
                                )
                            ],
                            explanation=(
                                f"Route '{target_cand.candidate_id}' has clearance "
                                f"{target_cand.verification.metrics.min_clearance_m}m; "
                                "can you improve clearance or justify the trade-off?"
                            ),
                            requested_action=action,
                            environment_revision=request.environment.revision,
                        )
                        challenges.append(ch)

                return AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=aid,
                    phase=DebatePhase.CHALLENGE,
                    round=request.round,
                    outcome=PhaseOutcome.SUCCESS,
                    challenges=challenges,
                    usage=self._usage(tools=1, model=1),
                )

            if request.phase == DebatePhase.REBUTTAL:
                if self.non_substantive_rebuttal:
                    # Returns generic fluff with NO response_to and NO evidence
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.REBUTTAL,
                        round=request.round,
                        outcome=PhaseOutcome.SUCCESS,
                        messages=[
                            Argument(
                                message_id=f"msg_fluff_r{request.round}_{aid}",
                                round=request.round,
                                phase=DebatePhase.REBUTTAL,
                                speaker_id=aid,
                                type=ArgumentType.REBUTTAL,
                                summary="I still think my plan is great.",
                                evidence_ids=[],
                                environment_revision=request.environment.revision,
                            )
                        ],
                        usage=self._usage(tools=0, model=1),
                    )

                if request.comparative_critique_mode and other_cands:
                    peer = other_cands[0]
                    if peer.verification.metrics is not None:
                        cmp_summary = (
                            f"Comparative review confirms '{peer.candidate_id}' achieves verified "
                            f"distance {peer.verification.metrics.distance_m}m; "
                            "no constraint defects found."
                        )
                    else:
                        cmp_summary = (
                            f"Comparative review confirms '{peer.candidate_id}' has "
                            f"outcome={peer.outcome.value}, valid={peer.verification.valid}."
                        )
                    msg = Argument(
                        message_id=f"msg_cmp_r{request.round}_{aid}",
                        round=request.round,
                        phase=DebatePhase.REBUTTAL,
                        speaker_id=aid,
                        type=ArgumentType.AGREEMENT,
                        target_agent_id=peer.agent_id,
                        target_candidate_id=peer.candidate_id,
                        summary=cmp_summary,
                        evidence_ids=[peer.verification.evidence_id],
                        environment_revision=request.environment.revision,
                    )
                    return AgentPhaseResult(
                        operation_id=request.operation_id,
                        agent_id=aid,
                        phase=DebatePhase.REBUTTAL,
                        round=request.round,
                        outcome=PhaseOutcome.SUCCESS,
                        messages=[msg],
                        usage=self._usage(tools=1, model=1),
                    )

                rebuttal_msgs: list[Argument] = []
                ref_reqs: list[RefinementRequest] = []
                round_reqs: list[RoundRequest] = []

                for ch in request.incoming_challenges:
                    if own_cand is None or own_cand.verification.metrics is None:
                        continue
                    wants_refine = (
                        aid == self.enable_refinement_for_agent
                        and request.round == 1
                        and ch.requested_action == RequestedAction.REFINE
                    )
                    action = RequestedAction.REFINE if wants_refine else RequestedAction.DEFEND
                    arg_type = ArgumentType.CONCESSION if wants_refine else ArgumentType.REBUTTAL
                    ch_hash = stable_digest(ch.challenge_id, length=8)
                    msg = Argument(
                        message_id=f"msg_reb_r{request.round}_{aid}_{ch_hash}",
                        round=request.round,
                        phase=DebatePhase.REBUTTAL,
                        speaker_id=aid,
                        type=arg_type,
                        target_agent_id=ch.challenger_agent_id,
                        target_candidate_id=own_cand.candidate_id,
                        response_to=ch.challenge_id,
                        summary=(
                            f"Conceding clearance weakness on '{own_cand.candidate_id}'; "
                            "requesting refined search."
                            if wants_refine
                            else (
                                f"Defending '{own_cand.candidate_id}' with verified metrics from "
                                f"{own_cand.verification.evidence_id}."
                            )
                        ),
                        claims=[
                            Claim(
                                claim_id=f"clm_reb_r{request.round}_{aid}_{ch_hash}",
                                candidate_id=own_cand.candidate_id,
                                evidence_id=own_cand.verification.evidence_id,
                                metric_key="min_clearance_m",
                                value=own_cand.verification.metrics.min_clearance_m,
                                unit="m",
                                relation=ClaimRelation.EQUALS,
                                explanation=(
                                    "Verified clearance metric from authoritative evidence."
                                ),
                            )
                        ],
                        evidence_ids=[own_cand.verification.evidence_id],
                        requested_action=action,
                        environment_revision=request.environment.revision,
                    )
                    rebuttal_msgs.append(msg)

                    if wants_refine:
                        ref_reqs.append(
                            RefinementRequest(
                                request_id=f"ref_r{request.round}_{aid}_{ch_hash}",
                                agent_id=aid,
                                round=request.round,
                                parent_candidate_id=own_cand.candidate_id,
                                challenge_ids=[ch.challenge_id],
                                reason="Address clearance challenge via multi-objective search.",
                            )
                        )
                    if self.always_request_round:
                        round_reqs.append(
                            RoundRequest(
                                request_id=f"rreq_r{request.round}_{aid}_{ch_hash}",
                                agent_id=aid,
                                round=request.round,
                                issue_id=ch.challenge_id,
                                evidence_ids=[own_cand.verification.evidence_id],
                                reason="Requesting extra round to re-evaluate trade-offs.",
                            )
                        )

                return AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=aid,
                    phase=DebatePhase.REBUTTAL,
                    round=request.round,
                    outcome=PhaseOutcome.SUCCESS,
                    messages=rebuttal_msgs,
                    refinement_requests=ref_reqs,
                    round_requests=round_reqs,
                    request_concession=any(
                        m.type == ArgumentType.CONCESSION for m in rebuttal_msgs
                    ),
                    usage=self._usage(tools=1, model=1),
                )

            if request.phase == DebatePhase.REFINEMENT:
                parent_id = (
                    request.target_refinement.parent_candidate_id
                    if request.target_refinement
                    else (own_cand.candidate_id if own_cand else None)
                )
                revised_cand = default_candidate_for_agent(
                    request,
                    revised=True,
                    parent_candidate_id=parent_id,
                )
                return AgentPhaseResult(
                    operation_id=request.operation_id,
                    agent_id=aid,
                    phase=DebatePhase.REFINEMENT,
                    round=request.round,
                    outcome=PhaseOutcome.SUCCESS,
                    new_candidates=[revised_cand],
                    new_evidence=[revised_cand.verification],
                    tool_records=[
                        ToolExecutionRecord(
                            tool_call_id=new_id("tool"),
                            tool_name="generate_path",
                            phase=DebatePhase.REFINEMENT,
                            agent_id=aid,
                            status="success",
                            evidence_id=revised_cand.verification.evidence_id,
                            candidate_id=revised_cand.candidate_id,
                            duration_ms=2.2,
                        )
                    ],
                    usage=self._usage(tools=1, model=1),
                )

            return AgentPhaseResult(
                operation_id=request.operation_id,
                agent_id=aid,
                phase=request.phase,
                round=request.round,
                outcome=PhaseOutcome.SUCCESS,
                usage=self._usage(tools=0, model=1),
            )
        finally:
            self.active_concurrency -= 1


@dataclass
class FakeJudgeModel:
    """Configurable deterministic JudgeModelPort test double."""

    mode: str = "select_top"
    forced_candidate_id: str | None = None
    repair_mode: str = "select_top"
    calls_made: int = 0
    tokens_unavailable: bool = False

    async def evaluate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model_profile: ModelProfile,
        timeout_s: float,
    ) -> JudgeModelCallResult:
        self.calls_made += 1
        del system_prompt, timeout_s

        # Parse eligibleRankedCandidates JSON block out of the user prompt deterministically
        import json

        marker = "JudgeRawDecision:\n\n"
        raw_part = user_prompt.split(marker, 1)[1]
        if "\n\nREPAIR REQUIRED:" in raw_part:
            raw_part = raw_part.split("\n\nREPAIR REQUIRED:", 1)[0]
        packet = json.loads(raw_part)
        ranked = packet["eligibleRankedCandidates"]
        excluded = packet["excludedCandidates"]

        active_mode = self.repair_mode if self.calls_made > 1 else self.mode
        usage = ResourceUsage(
            model_calls=1,
            input_tokens=None if self.tokens_unavailable else 200,
            output_tokens=None if self.tokens_unavailable else 80,
            total_tokens=None if self.tokens_unavailable else 280,
            tokens_available=not self.tokens_unavailable,
            latency_ms=3.5,
            actual_provider=model_profile.provider,
            actual_model_id=model_profile.model_id,
        )

        if active_mode == "provider_error":
            return JudgeModelCallResult(
                decision=None,
                usage=ResourceUsage(model_calls=1, failed_model_calls=1),
                error="Simulated judge provider outage.",
            )

        if active_mode == "pick_invalid_excluded" and excluded:
            bad_id = excluded[0]["candidateId"]
            return JudgeModelCallResult(
                decision=JudgeRawDecision(
                    selected_candidate_id=bad_id,
                    rationale="Attempting to pick excluded candidate.",
                    constraint_satisfaction_summary="Ignored collision.",
                    key_trade_offs=["Invalid choice"],
                    cited_evidence_ids=[ranked[0]["evidenceId"]],
                    debate_influenced_outcome=False,
                    debate_influence_summary="Invalid test.",
                ),
                usage=usage,
            )

        if active_mode == "pick_nonexistent":
            return JudgeModelCallResult(
                decision=JudgeRawDecision(
                    selected_candidate_id="cand_does_not_exist",
                    rationale="Hallucinated candidate ID.",
                    constraint_satisfaction_summary="None.",
                    key_trade_offs=["Bad ID"],
                    cited_evidence_ids=[ranked[0]["evidenceId"]],
                    debate_influenced_outcome=False,
                    debate_influence_summary="Bad test.",
                ),
                usage=usage,
            )

        if active_mode == "cite_missing_evidence":
            return JudgeModelCallResult(
                decision=JudgeRawDecision(
                    selected_candidate_id=ranked[0]["candidateId"],
                    rationale="Selected top candidate with bogus evidence.",
                    constraint_satisfaction_summary="All hard constraints satisfied.",
                    key_trade_offs=["Tradeoff verified."],
                    cited_evidence_ids=["ev_nonexistent_999"],
                    debate_influenced_outcome=False,
                    debate_influence_summary="Missing evidence test.",
                ),
                usage=usage,
            )

        if active_mode == "pick_out_of_tolerance" and len(ranked) > 1:
            lowest = ranked[-1]
            return JudgeModelCallResult(
                decision=JudgeRawDecision(
                    selected_candidate_id=lowest["candidateId"],
                    rationale="Attempting out-of-tolerance selection.",
                    constraint_satisfaction_summary="Hard constraints satisfied.",
                    key_trade_offs=["Out of tolerance"],
                    cited_evidence_ids=[lowest["evidenceId"]],
                    debate_influenced_outcome=False,
                    debate_influence_summary="Tolerance test.",
                    override_justification="Preferring lowest candidate despite big score gap.",
                ),
                usage=usage,
            )

        if active_mode == "select_second_within_tolerance" and len(ranked) > 1:
            second = ranked[1]
            return JudgeModelCallResult(
                decision=JudgeRawDecision(
                    selected_candidate_id=second["candidateId"],
                    rationale="Selected #2 candidate within configured score tolerance.",
                    constraint_satisfaction_summary="All mandatory constraints verified.",
                    key_trade_offs=[
                        "Marginally lower composite score traded for objective preference."
                    ],
                    rejected_alternatives=[
                        AlternativeSummary(
                            candidate_id=ranked[0]["candidateId"],
                            reason="Close score; alternative trade-off preferred.",
                        )
                    ],
                    cited_evidence_ids=[second["evidenceId"], ranked[0]["evidenceId"]],
                    debate_influenced_outcome=True,
                    debate_influence_summary="Debate highlighted trade-off within tolerance.",
                    override_justification=(
                        "Score difference is within tolerance and verified by "
                        f"{second['evidenceId']}."
                    ),
                ),
                usage=usage,
            )

        top = ranked[0]
        target = (
            next((r for r in ranked if r["candidateId"] == self.forced_candidate_id), top)
            if self.forced_candidate_id
            else top
        )
        alts = [
            AlternativeSummary(
                candidate_id=r["candidateId"],
                reason=f"Ranked #{r['rank']} with score {r['totalScore']:.2f}.",
            )
            for r in ranked
            if r["candidateId"] != target["candidateId"]
        ]
        return JudgeModelCallResult(
            decision=JudgeRawDecision(
                selected_candidate_id=target["candidateId"],
                rationale=(
                    f"Selected '{target['candidateId']}' (rank #{target['rank']}, "
                    f"score {target['totalScore']:.2f}) based on verified mission metrics."
                ),
                constraint_satisfaction_summary=(
                    "Goal reached, ordered checkpoints met, and zero hard constraint violations."
                ),
                key_trade_offs=[
                    f"Optimal composite balance under configured policy ({target['objective']})."
                ],
                rejected_alternatives=alts,
                cited_evidence_ids=[target["evidenceId"]],
                debate_influenced_outcome=target["parentCandidateId"] is not None,
                debate_influence_summary=(
                    "Debate refinement yielded a higher-scoring verified candidate."
                    if target["parentCandidateId"] is not None
                    else "Verified evidence from debate confirmed top ranking."
                ),
            ),
            usage=usage,
        )


class RecordingEventSink:
    """In-memory EventSink test double recording envelopes and optional failure injection."""

    def __init__(self, *, fail_on_types: set[str] | None = None) -> None:
        self.events: list[DebateEvent] = []
        self.fail_on_types = fail_on_types or set()

    async def publish(self, event: DebateEvent) -> str:
        if event.type in self.fail_on_types:
            raise RuntimeError(f"Simulated EventSink failure on '{event.type}'.")
        self.events.append(event)
        return f"stream-{len(self.events)}"

    @property
    def event_types(self) -> list[str]:
        return [e.type for e in self.events]
