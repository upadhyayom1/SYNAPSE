"""Deterministic AgentRuntime, JudgeModelPort, NavigationPort, and EventSink test doubles."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from typing import Any

from app.orchestration.ports import JudgeModelCallResult
from app.schemas.agent import ModelProfile, SafeAgentError, UsageMetrics
from app.schemas.common import (
    DebatePhase,
    ExecutionStatus,
    GridPoint,
    ObjectiveType,
    new_id,
    stable_digest,
)
from app.schemas.debate import (
    AgentPhaseRequest,
    AgentPhaseResult,
    AgentProposal,
    Argument,
    ArgumentType,
    Claim,
    RequestedAction,
    RoundRequest,
)
from app.schemas.events import DebateEvent
from app.schemas.judge import AlternativeSummary, JudgeRawDecision
from app.schemas.navigation import (
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    MissionConstraints,
    PathResultAdapter,
    PathSearchStatus,
    VerificationResultAdapter,
    ViolationRecord,
)
from app.schemas.trace import AgentExecutionTrace, ToolCallRecord
from tests.fixtures.scenarios import (
    make_environment_summary,
    make_mission_constraints,
    make_path_result,
)


def default_candidate_for_agent(
    req: AgentPhaseRequest,
    *,
    revised: bool = False,
    parent_candidate_id: str | None = None,
    invalid_collision: bool = False,
) -> PathResultAdapter:
    """Build deterministic verified PathResultAdapter fixtures tailored to agent objectives."""
    aid = req.agent_config.agent_id
    rev = req.environment_revision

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
        req.agent_config.objective,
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
            ViolationRecord(
                code="OBSTACLE_COLLISION",
                message="Path segment intersects obstacle cell (5, 9).",
                cell=GridPoint(row=5, col=9),
                severity="error",
            )
        ]
        if invalid_collision
        else []
    )
    return make_path_result(
        candidate_id=cand_id,
        agent_id=aid,
        objective=req.agent_config.objective,
        algorithm=req.agent_config.default_planner,
        environment_revision=rev,
        revision=2 if revised else 1,
        parent_candidate_id=parent_candidate_id,
        path=base["path"],
        status=PathSearchStatus.FOUND,
        valid=not invalid_collision,
        violations=violations,
        distance_m=base["distance_m"],
        turns=base["turns"],
        travel_time_s=base["travel_time_s"],
        energy=base["energy"],
        min_clearance_m=base["min_clearance_m"],
        compute_ms=base["compute_ms"],
        objective_cost=base["distance_m"],
    )


class _FixtureNavigationBacking:
    """In-memory NavigationPort backing FakeAgentRuntime to capture paths."""

    def __init__(self) -> None:
        self._queued: dict[tuple[str, str], PathResultAdapter] = {}
        self._by_id: dict[str, PathResultAdapter] = {}

    def register(self, key: tuple[str, str], cand: PathResultAdapter) -> None:
        self._queued[key] = cand
        self._by_id[cand.candidate_id] = cand

    async def get_environment_summary(
        self, session_id: str, environment_revision: int
    ) -> EnvironmentSummary:
        del session_id
        return make_environment_summary(revision=environment_revision)

    async def get_mission_constraints(
        self, session_id: str, environment_revision: int
    ) -> MissionConstraints:
        del session_id
        return make_mission_constraints(make_environment_summary(revision=environment_revision))

    async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
        key = (request.session_id, request.agent_id)
        if key in self._queued:
            return self._queued.pop(key)
        return make_path_result(
            candidate_id=f"cand_{request.agent_id}_r{request.revision}",
            agent_id=request.agent_id,
            objective=request.objective,
            algorithm=request.algorithm,
            environment_revision=request.environment_revision,
            revision=request.revision,
            parent_candidate_id=request.parent_candidate_id,
        )

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
        cand = self._by_id.get(request.candidate_id)
        if cand is not None and cand.verification is not None:
            return cand.verification
        fallback = make_path_result(
            candidate_id=request.candidate_id,
            agent_id=request.agent_id,
            objective=request.objective,
            algorithm=request.algorithm,
            environment_revision=request.environment_revision,
            path=request.path,
        )
        assert fallback.verification is not None
        return fallback.verification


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
    _nav_backing: _FixtureNavigationBacking = field(default_factory=_FixtureNavigationBacking)
    _navigation: Any = field(init=False, default=None)

    def __post_init__(self) -> None:
        self._navigation = self._nav_backing

    def _usage(self, *, tools: int = 1, model: int = 1) -> UsageMetrics:
        if self.tokens_unavailable:
            return UsageMetrics(
                model_calls=model,
                tool_calls=tools,
                actual_provider="fake",
                actual_model_id="deterministic-fake-v1",
            )
        return UsageMetrics(
            model_calls=model,
            tool_calls=tools,
            input_tokens=120 * model,
            output_tokens=60 * model,
            total_tokens=180 * model,
            latency_ms=4.0,
            actual_provider="fake",
            actual_model_id="deterministic-fake-v1",
        )

    def _build_result(
        self,
        request: AgentPhaseRequest,
        *,
        status: ExecutionStatus,
        usage: UsageMetrics,
        proposal: AgentProposal | None = None,
        argument: Argument | None = None,
        refined_candidate: PathResultAdapter | None = None,
        round_request: RoundRequest | None = None,
        candidate_ids: list[str] | None = None,
        evidence_ids: list[str] | None = None,
        tool_calls: list[ToolCallRecord] | None = None,
        error: SafeAgentError | None = None,
        explanation: str = "",
    ) -> AgentPhaseResult:
        aid = request.agent_config.agent_id
        tcs = tool_calls or []
        cids = candidate_ids or []
        eids = evidence_ids or []
        trace = AgentExecutionTrace(
            operation_id=request.operation_id,
            session_id=request.session_id,
            agent_id=aid,
            phase=request.phase,
            round_number=request.round_number,
            status=status,
            tool_calls=tcs,
            candidate_ids=cids,
            evidence_ids=eids,
            public_explanation=explanation,
            usage=usage,
            error=error,
        )
        return AgentPhaseResult(
            operation_id=request.operation_id,
            session_id=request.session_id,
            agent_id=aid,
            phase=request.phase,
            round_number=request.round_number,
            status=status,
            proposal=proposal,
            argument=argument,
            refined_candidate=refined_candidate,
            round_request=round_request,
            candidate_ids=cids,
            evidence_ids=eids,
            public_explanation=explanation,
            trace=trace,
            usage=usage,
            error=error,
        )

    async def execute(self, request: AgentPhaseRequest) -> AgentPhaseResult:
        self.requests_log.append(request)
        self.active_concurrency += 1
        self.max_observed_concurrency = max(self.max_observed_concurrency, self.active_concurrency)
        try:
            aid = request.agent_config.agent_id
            delay = self.delay_by_agent_s.get(aid, 0.002)
            if delay > 0:
                await asyncio.sleep(delay)

            rev = (
                request.environment_revision + 99
                if (
                    request.phase == DebatePhase.PROPOSAL
                    and aid in self.stale_revision_in_proposal
                )
                else request.environment_revision
            )

            if request.phase == DebatePhase.PROPOSAL:
                if aid in self.timeout_agents_in_proposal:
                    timeout_wait = 0.5
                    await asyncio.sleep(timeout_wait + 0.5)
                if aid in self.fail_agents_in_proposal:
                    return self._build_result(
                        request,
                        status=ExecutionStatus.PROVIDER_ERROR,
                        usage=UsageMetrics(model_calls=1),
                        error=SafeAgentError(
                            code="SIMULATED_PROVIDER_FAILURE",
                            message=f"Simulated outage for agent '{aid}'.",
                            retryable=True,
                            phase=DebatePhase.PROPOSAL,
                        ),
                    )
                if aid in self.proven_infeasible_agents:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_infeasible_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent_config.objective,
                        environment_revision=rev,
                        status=PathSearchStatus.INFEASIBLE,
                        valid=False,
                    )
                    self._nav_backing.register((request.session_id, aid), cand)
                    generated = await self._navigation.generate(
                        GeneratePathRequest(
                            session_id=request.session_id,
                            agent_id=aid,
                            environment_revision=rev,
                            objective=request.agent_config.objective,
                            algorithm=request.agent_config.default_planner,
                        )
                    )
                    ev_id = generated.verification.evidence_id if generated.verification else ""
                    prop = AgentProposal(
                        proposal_id=f"prop_{aid}",
                        session_id=request.session_id,
                        agent_id=aid,
                        agent_name=request.agent_config.name,
                        objective=request.agent_config.objective,
                        candidate_id=generated.candidate_id,
                        environment_revision=request.environment_revision,
                        algorithm=generated.algorithm,
                        strategy_summary="Planner proved route infeasibility under constraints.",
                        justification="Authoritative planner proved no feasible route exists.",
                        evidence_ids=[ev_id] if ev_id else [],
                    )
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                        proposal=prop,
                        candidate_ids=[generated.candidate_id],
                        evidence_ids=[ev_id] if ev_id else [],
                        explanation=prop.strategy_summary,
                    )
                if aid in self.search_limit_agents:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_limit_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent_config.objective,
                        environment_revision=rev,
                        status=PathSearchStatus.SEARCH_LIMIT,
                        valid=False,
                    )
                    self._nav_backing.register((request.session_id, aid), cand)
                    generated = await self._navigation.generate(
                        GeneratePathRequest(
                            session_id=request.session_id,
                            agent_id=aid,
                            environment_revision=rev,
                            objective=request.agent_config.objective,
                            algorithm=request.agent_config.default_planner,
                        )
                    )
                    ev_id = generated.verification.evidence_id if generated.verification else ""
                    prop = AgentProposal(
                        proposal_id=f"prop_{aid}",
                        session_id=request.session_id,
                        agent_id=aid,
                        agent_name=request.agent_config.name,
                        objective=request.agent_config.objective,
                        candidate_id=generated.candidate_id,
                        environment_revision=request.environment_revision,
                        algorithm=generated.algorithm,
                        strategy_summary="Planner reached node expansion limit.",
                        justification="Search expansion limit hit before goal.",
                        evidence_ids=[ev_id] if ev_id else [],
                    )
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                        proposal=prop,
                        candidate_ids=[generated.candidate_id],
                        evidence_ids=[ev_id] if ev_id else [],
                        explanation=prop.strategy_summary,
                    )

                cand = default_candidate_for_agent(
                    request,
                    invalid_collision=(aid in self.invalid_collision_agents),
                )
                if self.identical_paths:
                    cand = make_path_result(
                        candidate_id=f"cand_{aid}_identical_{request.session_id[-6:]}",
                        agent_id=aid,
                        objective=request.agent_config.objective,
                        environment_revision=rev,
                        path=[(5, c) for c in range(2, 18)],
                        distance_m=15.0,
                        turns=0,
                        travel_time_s=15.0,
                        energy=15.0,
                        min_clearance_m=1.0,
                        compute_ms=1.5,
                    )
                elif rev != request.environment_revision:
                    assert cand.verification is not None
                    cand = cand.model_copy(
                        update={
                            "environment_revision": rev,
                            "verification": cand.verification.model_copy(
                                update={"environment_revision": rev}
                            ),
                        }
                    )

                self._nav_backing.register((request.session_id, aid), cand)
                generated = await self._navigation.generate(
                    GeneratePathRequest(
                        session_id=request.session_id,
                        agent_id=aid,
                        environment_revision=rev,
                        objective=request.agent_config.objective,
                        algorithm=request.agent_config.default_planner,
                    )
                )
                assert generated.verification is not None
                ev_id = generated.verification.evidence_id
                prop = AgentProposal(
                    proposal_id=f"prop_{aid}_{request.session_id[-6:]}",
                    session_id=request.session_id,
                    agent_id=aid,
                    agent_name=request.agent_config.name,
                    objective=request.agent_config.objective,
                    candidate_id=generated.candidate_id,
                    revision=generated.revision,
                    environment_revision=request.environment_revision,
                    algorithm=generated.algorithm,
                    strategy_summary=(
                        f"Proposed {request.agent_config.default_planner.value} route optimizing "
                        f"{request.agent_config.objective.value}."
                    ),
                    justification=f"Verified metrics from {ev_id}.",
                    evidence_ids=[ev_id],
                )
                tc = ToolCallRecord(
                    tool_call_id=new_id("tool"),
                    tool_name="generate_path",
                    phase=DebatePhase.PROPOSAL,
                    status="ok",
                    candidate_id=generated.candidate_id,
                    evidence_id=ev_id,
                    duration_ms=2.0,
                )
                return self._build_result(
                    request,
                    status=ExecutionStatus.SUCCESS,
                    usage=self._usage(tools=1, model=1),
                    proposal=prop,
                    candidate_ids=[generated.candidate_id],
                    evidence_ids=[ev_id],
                    tool_calls=[tc],
                    explanation=prop.strategy_summary,
                )

            own_cands = sorted(
                request.own_candidates, key=lambda c: (c.revision, c.candidate_id)
            )
            own_cand = own_cands[-1] if own_cands else None
            other_cands = [c for c in request.public_candidates if c.agent_id != aid]
            other_scored_cands = [
                c
                for c in other_cands
                if c.verification is not None and c.verification.metrics is not None
            ]

            if request.phase == DebatePhase.ARGUMENT:
                if (
                    own_cand is None
                    or own_cand.verification is None
                    or own_cand.verification.metrics is None
                ):
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=0, model=1),
                    )
                claimed_dist = (
                    999.0
                    if self.inject_invalid_claim_for_agent == aid
                    else own_cand.verification.metrics.distance_m
                )
                arg = Argument(
                    message_id=f"msg_arg_r{request.round_number}_{aid}",
                    session_id=request.session_id,
                    round_number=request.round_number,
                    phase=DebatePhase.ARGUMENT,
                    speaker_id=aid,
                    speaker_name=request.agent_config.name,
                    argument_type=ArgumentType.ARGUMENT,
                    target_candidate_id=own_cand.candidate_id,
                    summary=(
                        f"{request.agent_config.name} advocates '{own_cand.candidate_id}' "
                        f"with verified distance {own_cand.verification.metrics.distance_m}m "
                        f"and clearance {own_cand.verification.metrics.min_clearance_m}m."
                    ),
                    claims=[
                        Claim(
                            claim_id=f"clm_arg_r{request.round_number}_{aid}",
                            target_candidate_id=own_cand.candidate_id,
                            environment_revision=request.environment_revision,
                            metric_name="distance_m",
                            claimed_value=claimed_dist,
                            unit="m",
                            statement="Verified distance from navigation evidence.",
                            evidence_id=own_cand.verification.evidence_id,
                        )
                    ],
                    evidence_ids=[own_cand.verification.evidence_id],
                )
                return self._build_result(
                    request,
                    status=ExecutionStatus.SUCCESS,
                    usage=self._usage(tools=1, model=1),
                    argument=arg,
                )

            if request.phase == DebatePhase.CHALLENGE:
                if (
                    self.no_challenges_mode
                    or not other_scored_cands
                    or own_cand is None
                    or own_cand.verification is None
                    or own_cand.verification.metrics is None
                ):
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                    )

                ch_arg: Argument | None = None
                if request.round_number == 1 or self.emit_duplicate_challenges:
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
                        and target_cand.verification is not None
                        and target_cand.verification.metrics is not None
                        and (
                            aid in ("agent_safety", "agent_shortest")
                            or self.emit_duplicate_challenges
                        )
                    ):
                        action = (
                            RequestedAction.REQUEST_REFINEMENT
                            if target_cand.agent_id == self.enable_refinement_for_agent
                            and request.round_number == 1
                            else RequestedAction.REQUEST_REBUTTAL
                        )
                        ch_arg = Argument(
                            message_id=f"ch_r{request.round_number}_{aid}_to_{target_cand.agent_id}",
                            session_id=request.session_id,
                            round_number=request.round_number,
                            phase=DebatePhase.CHALLENGE,
                            speaker_id=aid,
                            speaker_name=request.agent_config.name,
                            argument_type=ArgumentType.CHALLENGE,
                            target_agent_id=target_cand.agent_id,
                            target_candidate_id=target_cand.candidate_id,
                            summary=(
                                f"Route '{target_cand.candidate_id}' has clearance "
                                f"{target_cand.verification.metrics.min_clearance_m}m; "
                                "can you improve clearance or justify the trade-off?"
                            ),
                            claims=[
                                Claim(
                                    claim_id=f"clm_ch_r{request.round_number}_{aid}",
                                    target_candidate_id=target_cand.candidate_id,
                                    environment_revision=request.environment_revision,
                                    metric_name="min_clearance_m",
                                    claimed_value=target_cand.verification.metrics.min_clearance_m,
                                    unit="m",
                                    statement="Comparing target clearance against peers.",
                                    evidence_id=target_cand.verification.evidence_id,
                                )
                            ],
                            evidence_ids=[
                                own_cand.verification.evidence_id,
                                target_cand.verification.evidence_id,
                            ],
                            requested_action=action,
                        )

                return self._build_result(
                    request,
                    status=ExecutionStatus.SUCCESS,
                    usage=self._usage(tools=1, model=1),
                    argument=ch_arg,
                )

            if request.phase == DebatePhase.REBUTTAL:
                if self.non_substantive_rebuttal:
                    fluff = Argument(
                        message_id=f"msg_fluff_r{request.round_number}_{aid}",
                        session_id=request.session_id,
                        round_number=request.round_number,
                        phase=DebatePhase.REBUTTAL,
                        speaker_id=aid,
                        speaker_name=request.agent_config.name,
                        argument_type=ArgumentType.REBUTTAL,
                        summary="I still think my plan is great.",
                        evidence_ids=[],
                    )
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=0, model=1),
                        argument=fluff,
                    )

                if not request.incoming_challenges and other_cands:
                    peer = other_cands[0]
                    assert peer.verification is not None
                    if peer.verification.metrics is not None:
                        cmp_summary = (
                            f"Comparative review confirms '{peer.candidate_id}' achieves verified "
                            f"distance {peer.verification.metrics.distance_m}m; "
                            "no constraint defects found."
                        )
                    else:
                        cmp_summary = (
                            f"Comparative review confirms '{peer.candidate_id}' has "
                            f"status={peer.status.value}, valid={peer.verification.valid}."
                        )
                    cmp_arg = Argument(
                        message_id=f"msg_cmp_r{request.round_number}_{aid}",
                        session_id=request.session_id,
                        round_number=request.round_number,
                        phase=DebatePhase.REBUTTAL,
                        speaker_id=aid,
                        speaker_name=request.agent_config.name,
                        argument_type=ArgumentType.CONCESSION,
                        target_agent_id=peer.agent_id,
                        target_candidate_id=peer.candidate_id,
                        summary=cmp_summary,
                        evidence_ids=[peer.verification.evidence_id],
                    )
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                        argument=cmp_arg,
                    )

                if request.incoming_challenges and own_cand and own_cand.verification:
                    ch = request.incoming_challenges[0]
                    wants_refine = (
                        aid == self.enable_refinement_for_agent
                        and request.round_number == 1
                        and ch.requested_action == RequestedAction.REQUEST_REFINEMENT
                    )
                    action = (
                        RequestedAction.REQUEST_REFINEMENT
                        if wants_refine
                        else RequestedAction.NONE
                    )
                    arg_type = ArgumentType.CONCESSION if wants_refine else ArgumentType.REBUTTAL
                    ch_hash = stable_digest(ch.message_id, length=8)
                    claims_list: list[Claim] = []
                    if own_cand.verification.metrics is not None:
                        claims_list.append(
                            Claim(
                                claim_id=f"clm_reb_r{request.round_number}_{aid}_{ch_hash}",
                                target_candidate_id=own_cand.candidate_id,
                                environment_revision=request.environment_revision,
                                metric_name="min_clearance_m",
                                claimed_value=own_cand.verification.metrics.min_clearance_m,
                                unit="m",
                                statement="Verified clearance metric from authoritative evidence.",
                                evidence_id=own_cand.verification.evidence_id,
                            )
                        )
                    reb_arg = Argument(
                        message_id=f"msg_reb_r{request.round_number}_{aid}_{ch_hash}",
                        session_id=request.session_id,
                        round_number=request.round_number,
                        phase=DebatePhase.REBUTTAL,
                        speaker_id=aid,
                        speaker_name=request.agent_config.name,
                        argument_type=arg_type,
                        target_agent_id=ch.speaker_id,
                        target_candidate_id=own_cand.candidate_id,
                        response_to_message_id=ch.message_id,
                        summary=(
                            f"Conceding clearance weakness on '{own_cand.candidate_id}'; "
                            "requesting refined search."
                            if wants_refine
                            else (
                                f"Defending '{own_cand.candidate_id}' with verified metrics from "
                                f"{own_cand.verification.evidence_id}."
                            )
                        ),
                        claims=claims_list,
                        evidence_ids=[own_cand.verification.evidence_id],
                        requested_action=action,
                    )
                    round_req = (
                        RoundRequest(
                            request_id=f"rreq_r{request.round_number}_{aid}_{ch_hash}",
                            agent_id=aid,
                            round_number=request.round_number,
                            target_candidate_id=own_cand.candidate_id,
                            evidence_ids=[own_cand.verification.evidence_id],
                            reason="Requesting extra round to re-evaluate trade-offs.",
                        )
                        if self.always_request_round
                        else None
                    )
                    return self._build_result(
                        request,
                        status=ExecutionStatus.SUCCESS,
                        usage=self._usage(tools=1, model=1),
                        argument=reb_arg,
                        round_request=round_req,
                    )

            if request.phase == DebatePhase.REFINEMENT:
                parent_id = own_cand.candidate_id if own_cand else None
                revised_cand = default_candidate_for_agent(
                    request,
                    revised=True,
                    parent_candidate_id=parent_id,
                )
                self._nav_backing.register((request.session_id, aid), revised_cand)
                generated = await self._navigation.generate(
                    GeneratePathRequest(
                        session_id=request.session_id,
                        agent_id=aid,
                        environment_revision=request.environment_revision,
                        objective=request.agent_config.objective,
                        algorithm=request.agent_config.default_planner,
                        parent_candidate_id=parent_id,
                        revision=2,
                    )
                )
                assert generated.verification is not None
                ev_id = generated.verification.evidence_id
                tc = ToolCallRecord(
                    tool_call_id=new_id("tool"),
                    tool_name="generate_path",
                    phase=DebatePhase.REFINEMENT,
                    status="ok",
                    candidate_id=generated.candidate_id,
                    evidence_id=ev_id,
                    duration_ms=2.2,
                )
                return self._build_result(
                    request,
                    status=ExecutionStatus.SUCCESS,
                    usage=self._usage(tools=1, model=1),
                    refined_candidate=generated,
                    candidate_ids=[generated.candidate_id],
                    evidence_ids=[ev_id],
                    tool_calls=[tc],
                )

            return self._build_result(
                request,
                status=ExecutionStatus.SUCCESS,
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

        marker = "JudgeRawDecision:\n\n"
        raw_part = user_prompt.split(marker, 1)[1]
        if "\n\nREPAIR REQUIRED:" in raw_part:
            raw_part = raw_part.split("\n\nREPAIR REQUIRED:", 1)[0]
        packet = json.loads(raw_part)
        ranked = packet["eligibleRankedCandidates"]
        excluded = packet["excludedCandidates"]

        active_mode = self.repair_mode if self.calls_made > 1 else self.mode
        usage = UsageMetrics(
            model_calls=1,
            input_tokens=None if self.tokens_unavailable else 200,
            output_tokens=None if self.tokens_unavailable else 80,
            total_tokens=None if self.tokens_unavailable else 280,
            latency_ms=3.5,
            actual_provider=model_profile.provider,
            actual_model_id=model_profile.model_id,
        )

        if active_mode == "provider_error":
            return JudgeModelCallResult(
                decision=None,
                usage=UsageMetrics(model_calls=1),
                failed_model_calls=1,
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
