"""Unit tests for Stage 6 phase-scoped tools, permissions, caching, and isolation."""

from __future__ import annotations

import json

from app.schemas import (
    AgentConfig,
    AgentPhaseRequest,
    AgentProposal,
    DebatePhase,
    EnvironmentSummary,
    EvaluatePathRequest,
    GeneratePathRequest,
    GridPoint,
    MissionConstraints,
    ObjectiveType,
    PathResultAdapter,
    PathSearchStatus,
    PlannerType,
    VerificationResultAdapter,
    VerifiedMetrics,
)
from app.tools import ToolExecutionContext, ToolRegistry


class FakeNavigationPort:
    """In-memory fake NavigationPort counting generate/evaluate calls."""

    def __init__(self, *, infeasible: bool = False) -> None:
        self.infeasible = infeasible
        self.generate_calls: list[GeneratePathRequest] = []
        self.evaluate_calls: list[EvaluatePathRequest] = []

    async def get_environment_summary(
        self, session_id: str, environment_revision: int
    ) -> EnvironmentSummary:
        return EnvironmentSummary(
            environment_id="env_1",
            environment_revision=environment_revision,
            rows=5,
            cols=5,
            start=GridPoint(row=0, col=0),
            goal=GridPoint(row=4, col=4),
            obstacle_count=2,
            obstacle_density=0.08,
        )

    async def get_mission_constraints(
        self, session_id: str, environment_revision: int
    ) -> MissionConstraints:
        return MissionConstraints(environment_revision=environment_revision)

    async def generate(self, request: GeneratePathRequest) -> PathResultAdapter:
        self.generate_calls.append(request)
        if self.infeasible:
            return PathResultAdapter(
                candidate_id=f"cand_{len(self.generate_calls)}",
                agent_id=request.agent_id,
                revision=request.revision,
                parent_candidate_id=request.parent_candidate_id,
                environment_revision=request.environment_revision,
                algorithm=request.algorithm,
                objective=request.objective,
                status=PathSearchStatus.INFEASIBLE,
                path=None,
                verification=VerificationResultAdapter(
                    evidence_id=f"ev_{len(self.generate_calls)}",
                    valid=False,
                    environment_revision=request.environment_revision,
                ),
            )

        ev_id = f"ev_{request.agent_id}_{request.revision}"
        cand_id = f"cand_{request.agent_id}_{request.revision}"
        return PathResultAdapter(
            candidate_id=cand_id,
            agent_id=request.agent_id,
            revision=request.revision,
            parent_candidate_id=request.parent_candidate_id,
            environment_revision=request.environment_revision,
            algorithm=request.algorithm,
            objective=request.objective,
            status=PathSearchStatus.FOUND,
            path=[GridPoint(row=0, col=0), GridPoint(row=0, col=1), GridPoint(row=1, col=1)],
            path_hash="abc123",
            verification=VerificationResultAdapter(
                evidence_id=ev_id,
                valid=True,
                environment_revision=request.environment_revision,
                metrics=VerifiedMetrics(
                    distance_m=2.0,
                    turns=1,
                    travel_time_s=2.0,
                    energy=2.0,
                    min_clearance_m=1.0,
                    objective_cost=2.0,
                    nodes_expanded=5,
                    compute_ms=0.3,
                ),
            ),
        )

    async def evaluate(self, request: EvaluatePathRequest) -> VerificationResultAdapter:
        self.evaluate_calls.append(request)
        return VerificationResultAdapter(
            evidence_id=f"ev_eval_{len(self.evaluate_calls)}",
            valid=True,
            environment_revision=request.environment_revision,
            metrics=VerifiedMetrics(
                distance_m=2.0,
                turns=1,
                travel_time_s=2.0,
                energy=2.0,
                min_clearance_m=1.0,
                objective_cost=2.0,
                nodes_expanded=0,
                compute_ms=0.1,
            ),
        )


def _make_request(
    phase: DebatePhase,
    *,
    with_public: bool = False,
    own_candidates: list[PathResultAdapter] | None = None,
) -> AgentPhaseRequest:
    cfg = AgentConfig(
        agent_id="agent_eff",
        name="Efficiency Agent",
        objective=ObjectiveType.SHORTEST_PATH,
        allowed_planners=[PlannerType.ASTAR, PlannerType.DIJKSTRA],
        default_planner=PlannerType.ASTAR,
    )
    comp_ver = VerificationResultAdapter(
        evidence_id="ev_comp",
        valid=True,
        environment_revision=1,
        metrics=VerifiedMetrics(
            distance_m=4.0,
            turns=2,
            travel_time_s=4.5,
            energy=4.0,
            min_clearance_m=2.0,
            objective_cost=4.0,
            nodes_expanded=9,
            compute_ms=0.5,
        ),
    )
    comp_cand = PathResultAdapter(
        candidate_id="cand_comp",
        agent_id="agent_safe",
        revision=1,
        environment_revision=1,
        algorithm=PlannerType.RISK_ASTAR,
        objective=ObjectiveType.SAFETY,
        status=PathSearchStatus.FOUND,
        path=[GridPoint(row=0, col=0), GridPoint(row=1, col=0)],
        verification=comp_ver,
    )
    comp_prop = AgentProposal(
        session_id="sess_1",
        agent_id="agent_safe",
        agent_name="Safety Agent",
        objective=ObjectiveType.SAFETY,
        candidate_id="cand_comp",
        environment_revision=1,
        algorithm=PlannerType.RISK_ASTAR,
        strategy_summary="High clearance path",
        justification="Clearance 2.0m",
        evidence_ids=["ev_comp"],
    )
    return AgentPhaseRequest(
        session_id="sess_1",
        round_number=1,
        phase=phase,
        environment_revision=1,
        agent_config=cfg,
        own_candidates=own_candidates or [],
        public_proposals=[comp_prop] if with_public else [],
        public_candidates=[comp_cand] if with_public else [],
    )


async def test_phase_tool_permissions_and_cross_agent_isolation() -> None:
    """PROPOSAL blocks get_agent_proposal/compare_paths; invalid tool names/args are rejected."""
    nav = FakeNavigationPort()
    reg = ToolRegistry()
    ctx = ToolExecutionContext.from_request(
        _make_request(DebatePhase.PROPOSAL, with_public=True),
        navigation=nav,
    )

    # Even if public_proposals were passed, context must isolate them in PROPOSAL
    assert ctx.known_public_proposals == {}
    permitted = {t.name for t in reg.get_tools_for_phase(ctx)}
    assert permitted == {"get_environment", "get_constraints", "generate_path", "submit_proposal"}

    # Calling competitor-read or unknown tool fails cleanly
    out_raw, rec = await reg.execute_tool_call(
        ctx,
        tool_name="get_agent_proposal",
        raw_args={"target_agent_id": "agent_safe"},
        tool_call_id="tc_1",
    )
    assert rec.status == "rejected"
    assert rec.error_code == "TOOL_NOT_PERMITTED"
    assert "TOOL_NOT_PERMITTED" in out_raw

    out_unknown, rec_unknown = await reg.execute_tool_call(
        ctx,
        tool_name="rm_rf_shell",
        raw_args={},
        tool_call_id="tc_2",
    )
    assert rec_unknown.status == "rejected"
    assert "TOOL_NOT_PERMITTED" in out_unknown


async def test_generate_duplicate_protection_and_submit_proposal_ownership() -> None:
    """Duplicate identical tool calls are skipped; submit_proposal validates ownership."""
    nav = FakeNavigationPort()
    reg = ToolRegistry()
    ctx = ToolExecutionContext.from_request(_make_request(DebatePhase.PROPOSAL), navigation=nav)

    # Disallowed planner rejected
    _, bad_planner = await reg.execute_tool_call(
        ctx,
        tool_name="generate_path",
        raw_args={"algorithm": "bfs"},
        tool_call_id="tc_bad_plan",
    )
    assert bad_planner.status == "rejected"
    assert bad_planner.error_code == "TOOL_VALIDATION_ERROR"

    # Generate valid path
    out1, rec1 = await reg.execute_tool_call(
        ctx,
        tool_name="generate_path",
        raw_args={"algorithm": "astar"},
        tool_call_id="tc_gen1",
    )
    assert rec1.status == "ok"
    assert len(nav.generate_calls) == 1
    assert nav.generate_calls[0].session_id == "sess_1"
    assert nav.generate_calls[0].agent_id == "agent_eff"

    # Duplicate identical call returns cached result without calling NavigationPort again
    out2, rec2 = await reg.execute_tool_call(
        ctx,
        tool_name="generate_path",
        raw_args={"algorithm": "astar"},
        tool_call_id="tc_gen2",
    )
    assert rec2.status == "duplicate_skipped"
    assert out1 == out2
    assert len(nav.generate_calls) == 1

    # Submitting fabricated candidateId rejected
    _, bad_sub = await reg.execute_tool_call(
        ctx,
        tool_name="submit_proposal",
        raw_args={
            "candidate_id": "cand_invented",
            "strategy_summary": "fake",
            "justification": "fake",
            "evidence_ids": ["ev_agent_eff_1"],
        },
        tool_call_id="tc_bad_sub",
    )
    assert bad_sub.status == "rejected"

    # Submitting real issued candidate succeeds
    gen_data = json.loads(out1)
    _, good_sub = await reg.execute_tool_call(
        ctx,
        tool_name="submit_proposal",
        raw_args={
            "candidate_id": gen_data["candidateId"],
            "strategy_summary": "Shortest A* route.",
            "justification": "Verified distance is 2.0 m.",
            "evidence_ids": [gen_data["verification"]["evidenceId"]],
        },
        tool_call_id="tc_good_sub",
    )
    assert good_sub.status == "ok"
    assert ctx.submitted_proposal is not None
    assert ctx.submitted_proposal.candidate_id == gen_data["candidateId"]


async def test_evaluate_cache_reuse_compare_and_debate_tools() -> None:
    """Unchanged verified paths reuse cached evidence; post-barrier tools enforce scope."""
    nav = FakeNavigationPort()
    reg = ToolRegistry()

    # Run generation first to get an own candidate
    prop_ctx = ToolExecutionContext.from_request(
        _make_request(DebatePhase.PROPOSAL), navigation=nav
    )
    gen_out, _ = await reg.execute_tool_call(
        prop_ctx,
        tool_name="generate_path",
        raw_args={"algorithm": "astar"},
        tool_call_id="tc_g",
    )
    own_cand = next(iter(prop_ctx.generated_candidates.values()))

    # Refinement phase: evaluate_path on unchanged own candidate reuses cached verification
    ref_ctx = ToolExecutionContext.from_request(
        _make_request(DebatePhase.REFINEMENT, with_public=True, own_candidates=[own_cand]),
        navigation=nav,
    )
    eval_out, eval_rec = await reg.execute_tool_call(
        ref_ctx,
        tool_name="evaluate_path",
        raw_args={"candidate_id": own_cand.candidate_id},
        tool_call_id="tc_eval_same",
    )
    assert eval_rec.status == "ok"
    assert len(nav.evaluate_calls) == 0
    assert json.loads(eval_out)["evidenceId"] == own_cand.verification.evidence_id  # type: ignore[union-attr]

    # Challenge phase: compare_paths and request_rebuttal
    chal_ctx = ToolExecutionContext.from_request(
        _make_request(DebatePhase.CHALLENGE, with_public=True, own_candidates=[own_cand]),
        navigation=nav,
    )
    cmp_out, cmp_rec = await reg.execute_tool_call(
        chal_ctx,
        tool_name="compare_paths",
        raw_args={"candidate_ids": [own_cand.candidate_id, "cand_comp"]},
        tool_call_id="tc_cmp",
    )
    assert cmp_rec.status == "ok"
    assert len(json.loads(cmp_out)["comparisons"]) == 2

    _, reb_rec = await reg.execute_tool_call(
        chal_ctx,
        tool_name="request_rebuttal",
        raw_args={
            "target_agent_id": "agent_safe",
            "target_candidate_id": "cand_comp",
            "claim": "Candidate takes double the distance.",
            "evidence_ids": ["ev_comp"],
        },
        tool_call_id="tc_reb",
    )
    assert reb_rec.status == "ok"
    assert len(chal_ctx.rebuttal_requests) == 1

    # Rebuttal phase: request_round
    reb_ctx = ToolExecutionContext.from_request(
        _make_request(DebatePhase.REBUTTAL, with_public=True, own_candidates=[own_cand]),
        navigation=nav,
    )
    _, rnd_rec = await reg.execute_tool_call(
        reb_ctx,
        tool_name="request_round",
        raw_args={
            "reason": "Clearance vs distance trade-off unresolved.",
            "target_candidate_id": "cand_comp",
            "evidence_ids": ["ev_comp"],
        },
        tool_call_id="tc_rnd",
    )
    assert rnd_rec.status == "ok"
    assert len(reb_ctx.round_requests) == 1
