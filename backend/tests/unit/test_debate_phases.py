"""Unit tests for Stage 8: all five debate phases with multiple independent agents."""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage

from app.agents.factory import build_default_agent_configs
from app.agents.provider import FakeChatModel, LLMProviderClient
from app.agents.runtime import BoundedAgentRuntime
from app.core.config import Settings
from app.schemas import (
    AgentPhaseRequest,
    ArgumentType,
    DebatePhase,
    ExecutionStatus,
    ModelProfile,
    PlannerType,
    RequestedAction,
)
from tests.unit.test_tools import FakeNavigationPort


def _settings() -> Settings:
    return Settings(_env_file=None)  # type: ignore[arg-type]


async def test_all_five_debate_phases_across_two_independent_agents() -> None:
    """Two configured agents execute PROPOSAL -> ARGUMENT -> CHALLENGE -> REBUTTAL -> REFINEMENT."""
    fake_profile = ModelProfile(provider="fake", model_id="fake-v1")
    configs = build_default_agent_configs(2, model_profile=fake_profile)
    eff_cfg, safe_cfg = configs[0], configs[1]

    eff_fake = FakeChatModel(
        responses=[
            # Phase 1: PROPOSAL
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "e_p1"}
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": "cand_agent_efficiency_1",
                        "strategySummary": "Shortest A* path.",
                        "justification": "Verified 2.0 m path.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_efficiency_1"],
                    }
                )
            ),
            # Phase 2: ARGUMENT
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "argument",
                        "summary": "Minimizes distance_m at 2.0 m with 1 turn.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_efficiency_1"],
                        "requestedAction": "none",
                    }
                )
            ),
            # Phase 4: REBUTTAL (addressing Safety Agent's challenge)
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "request_round",
                        "args": {
                            "reason": "Want to evaluate wider-clearance alternative.",
                            "target_candidate_id": "cand_agent_safety_1",
                            "evidence_ids": ["ev_agent_safety_1"],
                        },
                        "id": "e_reb1",
                    }
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "rebuttal",
                        "targetAgentId": "agent_safety",
                        "targetCandidateId": "cand_agent_efficiency_1",
                        "summary": "Conceding clearance trade-off; requesting refinement round.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_efficiency_1", "ev_agent_safety_1"],
                        "requestedAction": "request_round",
                    }
                )
            ),
            # Phase 5: REFINEMENT (linked to parent candidate)
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "generate_path",
                        "args": {
                            "algorithm": "dijkstra",
                            "parent_candidate_id": "cand_agent_efficiency_1",
                        },
                        "id": "e_ref1",
                    }
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "refinement_note",
                        "summary": "Refined path using Dijkstra linked to parent.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_efficiency_2"],
                        "requestedAction": "none",
                        "noImprovement": False,
                        "refinedCandidateId": "cand_agent_efficiency_2",
                    }
                )
            ),
        ]
    )

    safe_fake = FakeChatModel(
        responses=[
            # Phase 1: PROPOSAL
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "risk_astar"}, "id": "s_p1"}
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": "cand_agent_safety_1",
                        "strategySummary": "Risk-aware clearance route.",
                        "justification": "Prioritizes obstacle clearance.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_safety_1"],
                    }
                )
            ),
            # Phase 3: CHALLENGE targeting Efficiency Agent
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "compare_paths",
                        "args": {
                            "candidate_ids": ["cand_agent_safety_1", "cand_agent_efficiency_1"]
                        },
                        "id": "s_c1",
                    }
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "challenge",
                        "targetAgentId": "agent_efficiency",
                        "targetCandidateId": "cand_agent_efficiency_1",
                        "summary": "Efficiency route has tight clearance compared to safety route.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_efficiency_1", "ev_agent_safety_1"],
                        "requestedAction": "request_rebuttal",
                    }
                )
            ),
        ]
    )

    nav = FakeNavigationPort()
    runtime = BoundedAgentRuntime(
        navigation=nav,
        settings=_settings(),
        provider_overrides={
            eff_cfg.agent_id: LLMProviderClient(
                primary_model=eff_fake,
                primary_provider="fake",
                primary_model_id="fake",
                max_retries=0,
            ),
            safe_cfg.agent_id: LLMProviderClient(
                primary_model=safe_fake,
                primary_provider="fake",
                primary_model_id="fake",
                max_retries=0,
            ),
        },
    )

    # 1. Parallel independent proposals
    eff_prop_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=1,
            agent_config=eff_cfg,
        )
    )
    safe_prop_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=1,
            agent_config=safe_cfg,
        )
    )
    assert eff_prop_res.status == ExecutionStatus.SUCCESS
    assert safe_prop_res.status == ExecutionStatus.SUCCESS
    assert eff_prop_res.proposal is not None and safe_prop_res.proposal is not None

    eff_cand_1 = nav_cand_from_prop = eff_prop_res.proposal.candidate_id
    assert nav_cand_from_prop == "cand_agent_efficiency_1"

    # Retrieve generated candidates from nav calls or reconstruct via execute trace
    # Build Phase 2, 3, 4, 5 requests using proposal outputs
    # Note: in real orchestrator, M2 passes PathResultAdapter objects; reuse via re-run or helper
    from app.schemas import EvaluatePathRequest, GeneratePathRequest

    eff_cand_obj = await nav.generate(
        GeneratePathRequest(
            session_id="sess_debate",
            agent_id=eff_cfg.agent_id,
            environment_revision=1,
            objective=eff_cfg.objective,
            algorithm=PlannerType.ASTAR,
            revision=1,
        )
    )
    safe_cand_obj = await nav.generate(
        GeneratePathRequest(
            session_id="sess_debate",
            agent_id=safe_cfg.agent_id,
            environment_revision=1,
            objective=safe_cfg.objective,
            algorithm=PlannerType.RISK_ASTAR,
            revision=1,
        )
    )
    assert isinstance(EvaluatePathRequest, type)

    # 2. ARGUMENT
    eff_arg_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.ARGUMENT,
            environment_revision=1,
            agent_config=eff_cfg,
            own_proposal=eff_prop_res.proposal,
            own_candidates=[eff_cand_obj],
            public_proposals=[eff_prop_res.proposal, safe_prop_res.proposal],
            public_candidates=[eff_cand_obj, safe_cand_obj],
        )
    )
    assert eff_arg_res.status == ExecutionStatus.SUCCESS
    assert eff_arg_res.argument is not None
    assert eff_arg_res.argument.target_candidate_id == eff_cand_1

    # 3. CHALLENGE
    safe_chal_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.CHALLENGE,
            environment_revision=1,
            agent_config=safe_cfg,
            own_proposal=safe_prop_res.proposal,
            own_candidates=[safe_cand_obj],
            public_proposals=[eff_prop_res.proposal, safe_prop_res.proposal],
            public_candidates=[eff_cand_obj, safe_cand_obj],
        )
    )
    assert safe_chal_res.status == ExecutionStatus.SUCCESS
    assert safe_chal_res.argument is not None
    assert safe_chal_res.argument.argument_type == ArgumentType.CHALLENGE
    assert safe_chal_res.argument.target_candidate_id == eff_cand_1

    # 4. REBUTTAL
    eff_reb_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.REBUTTAL,
            environment_revision=1,
            agent_config=eff_cfg,
            own_proposal=eff_prop_res.proposal,
            own_candidates=[eff_cand_obj],
            public_proposals=[eff_prop_res.proposal, safe_prop_res.proposal],
            public_candidates=[eff_cand_obj, safe_cand_obj],
            incoming_challenges=[safe_chal_res.argument],
        )
    )
    assert eff_reb_res.status == ExecutionStatus.SUCCESS
    assert eff_reb_res.argument is not None
    assert eff_reb_res.argument.response_to_message_id == safe_chal_res.argument.message_id
    assert eff_reb_res.argument.requested_action == RequestedAction.REQUEST_ROUND
    assert eff_reb_res.round_request is not None

    # 5. REFINEMENT
    eff_ref_res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_debate",
            round_number=1,
            phase=DebatePhase.REFINEMENT,
            environment_revision=1,
            agent_config=eff_cfg,
            own_proposal=eff_prop_res.proposal,
            own_candidates=[eff_cand_obj],
            public_proposals=[eff_prop_res.proposal, safe_prop_res.proposal],
            public_candidates=[eff_cand_obj, safe_cand_obj],
            incoming_challenges=[safe_chal_res.argument],
        )
    )
    assert eff_ref_res.status == ExecutionStatus.SUCCESS
    assert eff_ref_res.refined_candidate is not None
    assert eff_ref_res.refined_candidate.parent_candidate_id == eff_cand_1
    assert eff_ref_res.refined_candidate.candidate_id == "cand_agent_efficiency_2"
    # Original candidate preserved in trace candidate_ids
    assert eff_cand_1 in eff_ref_res.candidate_ids


async def test_refinement_no_improvement_and_invalid_rebuttal_target() -> None:
    """Refinement supports explicit no_improvement; rebuttal rejects unknown responseTo."""
    fake_profile = ModelProfile(provider="fake", model_id="fake-v1")
    cfg = build_default_agent_configs(2, model_profile=fake_profile)[0]

    fake = FakeChatModel(
        responses=[
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "refinement_note",
                        "summary": "Original candidate remains optimal; no improvement found.",
                        "claims": [],
                        "evidenceIds": ["ev_1"],
                        "requestedAction": "none",
                        "noImprovement": True,
                        "refinedCandidateId": None,
                    }
                )
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "argumentType": "rebuttal",
                        "responseToMessageId": "msg_does_not_exist",
                        "summary": "Replying to nonexistent challenge.",
                        "claims": [],
                        "evidenceIds": [],
                        "requestedAction": "none",
                    }
                )
            ),
        ]
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={
            cfg.agent_id: LLMProviderClient(
                primary_model=fake,
                primary_provider="fake",
                primary_model_id="fake",
                max_retries=0,
            )
        },
    )

    no_imp = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_no_imp",
            round_number=1,
            phase=DebatePhase.REFINEMENT,
            environment_revision=1,
            agent_config=cfg,
        )
    )
    assert no_imp.status == ExecutionStatus.SUCCESS
    assert no_imp.refined_candidate is None

    from app.schemas import Argument

    bad_reb = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_bad_reb",
            round_number=1,
            phase=DebatePhase.REBUTTAL,
            environment_revision=1,
            agent_config=cfg,
            incoming_challenges=[
                Argument(
                    session_id="sess_bad_reb",
                    round_number=1,
                    phase=DebatePhase.CHALLENGE,
                    speaker_id="agent_safety",
                    speaker_name="Safety Agent",
                    argument_type=ArgumentType.CHALLENGE,
                    summary="Valid challenge",
                )
            ],
        )
    )
    assert bad_reb.status == ExecutionStatus.INVALID_OUTPUT
    assert bad_reb.error is not None
    assert bad_reb.error.code == "INVALID_REBUTTAL_TARGET"
