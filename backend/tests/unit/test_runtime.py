"""Unit tests for Stage 7 BoundedAgentRuntime (budgets, repair, invalid outputs, cancel)."""

from __future__ import annotations

import json
from datetime import timedelta

from langchain_core.messages import AIMessage
from langchain_groq import ChatGroq
from pydantic import SecretStr

from app.agents.provider import FakeChatModel, LLMProviderClient
from app.agents.runtime import BoundedAgentRuntime
from app.core.config import Settings
from app.schemas import (
    AgentConfig,
    AgentPhaseRequest,
    DebatePhase,
    ExecutionBudget,
    ExecutionStatus,
    ObjectiveType,
    PlannerType,
    utc_now,
)
from tests.fixtures.scenarios import make_path_result
from tests.unit.test_tools import FakeNavigationPort


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


def _proposal_request(*, budget: ExecutionBudget | None = None, cancelled: bool = False):
    return AgentPhaseRequest(
        session_id="sess_rt",
        round_number=1,
        phase=DebatePhase.PROPOSAL,
        environment_revision=1,
        agent_config=AgentConfig(
            agent_id="agent_eff",
            name="Efficiency Agent",
            objective=ObjectiveType.SHORTEST_PATH,
            allowed_planners=[PlannerType.ASTAR],
            default_planner=PlannerType.ASTAR,
        ),
        budget=budget
        or ExecutionBudget(max_model_calls=5, max_tool_calls=5, max_repair_attempts=1),
        cancelled=cancelled,
    )


async def test_runtime_happy_path_tool_loop_and_structured_finalization() -> None:
    """Runtime executes tool calls then finalizes structured AgentProposal cleanly."""
    fake = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "tc_1"}
                ],
                usage_metadata={"input_tokens": 50, "output_tokens": 20, "total_tokens": 70},
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": "cand_agent_eff_1",
                        "strategySummary": "Shortest A* path.",
                        "justification": "Verified distance is 2.0 m.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_eff_1"],
                        "uncertaintyNotes": "",
                    }
                ),
                usage_metadata={"input_tokens": 60, "output_tokens": 30, "total_tokens": 90},
            ),
        ]
    )
    client = LLMProviderClient(
        primary_model=fake,
        primary_provider="fake",
        primary_model_id="fake-v1",
        max_retries=0,
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={"agent_eff": client},
    )

    result = await runtime.execute(_proposal_request())
    assert result.status == ExecutionStatus.SUCCESS
    assert result.proposal is not None
    assert result.proposal.candidate_id == "cand_agent_eff_1"
    assert result.usage.model_calls == 2
    assert result.usage.tool_calls == 1
    assert result.usage.total_tokens == 160
    assert result.trace.status == ExecutionStatus.SUCCESS


async def test_groq_comparative_rebuttal_uses_one_structured_call(monkeypatch) -> None:
    peer = make_path_result(
        candidate_id="peer-route", agent_id="peer", objective=ObjectiveType.SAFETY
    )
    evidence = peer.verification
    assert evidence
    chat = ChatGroq(model="openai/gpt-oss-120b", api_key=SecretStr("gsk_dummy_test_key"))
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        assert "tools" not in kwargs
        assert kwargs["response_format"]["json_schema"]["strict"] is True
        assert evidence.evidence_id in str(kwargs["messages"])
        return {"choices": [{"finish_reason": "stop", "message": {
            "role": "assistant",
            "content": json.dumps({
                "argumentType": "concession",
                "targetCandidateId": peer.candidate_id,
                "targetAgentId": peer.agent_id,
                "summary": "The competing route meets the verified mission constraints.",
                "evidenceIds": [evidence.evidence_id],
            }),
        }}]}

    monkeypatch.setattr(chat.async_client, "create", create)
    client = LLMProviderClient(
        primary_model=chat, primary_provider="groq", primary_model_id="openai/gpt-oss-120b",
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(), settings=_settings(),
        provider_overrides={"agent_eff": client},
    )
    request = _proposal_request().model_copy(update={
        "phase": DebatePhase.REBUTTAL,
        "public_candidates": [peer],
        "evidence_catalog": {evidence.evidence_id: evidence},
    })
    result = await runtime.execute(request)
    assert result.status == ExecutionStatus.SUCCESS
    assert result.argument and result.argument.evidence_ids == [evidence.evidence_id]
    assert len(calls) == result.usage.model_calls == 1
    assert not result.trace.tool_calls


async def test_runtime_repairs_malformed_structured_output_once() -> None:
    """Runtime performs at most 1 repair pass when structured output fails validation."""
    fake = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "tc_1"}
                ],
            ),
            AIMessage(content="Prose summary instead of JSON."),
            AIMessage(content="MALFORMED NOT JSON"),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": "cand_agent_eff_1",
                        "strategySummary": "Repaired proposal.",
                        "justification": "Verified distance 2.0 m.",
                        "claims": [],
                        "evidenceIds": ["ev_agent_eff_1"],
                    }
                )
            ),
        ]
    )
    client = LLMProviderClient(
        primary_model=fake,
        primary_provider="fake",
        primary_model_id="fake-v1",
        max_retries=0,
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={"agent_eff": client},
    )

    result = await runtime.execute(_proposal_request())
    assert result.status == ExecutionStatus.SUCCESS
    assert result.usage.repair_attempts == 1
    assert result.proposal is not None
    assert result.proposal.strategy_summary == "Repaired proposal."


async def test_runtime_rejects_fabricated_candidate_and_handles_infeasible_no_candidate() -> None:
    """Runtime refuses fabricated candidate IDs and returns NO_CANDIDATE when planner fails."""
    fake_bad_id = FakeChatModel(
        responses=[
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": False,
                        "candidateId": "cand_fabricated_999",
                        "strategySummary": "Invented route.",
                        "justification": "Fabricated.",
                        "claims": [],
                        "evidenceIds": ["ev_fake"],
                    }
                )
            )
        ]
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=fake_bad_id,
                primary_provider="fake",
                primary_model_id="fake-v1",
                max_retries=0,
            )
        },
    )
    res_bad = await runtime.execute(_proposal_request())
    assert res_bad.status == ExecutionStatus.INVALID_OUTPUT
    assert res_bad.proposal is None

    fake_infeasible = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "tc_1"}
                ],
            ),
            AIMessage(
                content=json.dumps(
                    {
                        "noCandidate": True,
                        "candidateId": None,
                        "strategySummary": "Route infeasible.",
                        "justification": "Planner confirmed no route exists.",
                        "claims": [],
                        "evidenceIds": [],
                    }
                )
            ),
        ]
    )
    runtime_inf = BoundedAgentRuntime(
        navigation=FakeNavigationPort(infeasible=True),
        settings=_settings(),
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=fake_infeasible,
                primary_provider="fake",
                primary_model_id="fake-v1",
                max_retries=0,
            )
        },
    )
    res_inf = await runtime_inf.execute(_proposal_request())
    assert res_inf.status == ExecutionStatus.NO_CANDIDATE
    assert res_inf.proposal is None


async def test_runtime_enforces_budgets_deadline_and_cancellation() -> None:
    """Runtime enforces model/tool/token budgets, deadline_utc, and cancellation cleanly."""
    # Pre-cancelled
    runtime = BoundedAgentRuntime(navigation=FakeNavigationPort(), settings=_settings())
    cancelled_res = await runtime.execute(_proposal_request(cancelled=True))
    assert cancelled_res.status == ExecutionStatus.CANCELLED

    # Tool budget exhausted
    loop_fake = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"name": "get_environment", "args": {}, "id": "tc_1"}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"name": "get_constraints", "args": {}, "id": "tc_2"}],
            ),
        ]
    )
    rt_budget = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=loop_fake,
                primary_provider="fake",
                primary_model_id="fake-v1",
                max_retries=0,
            )
        },
    )
    res_tool_cap = await rt_budget.execute(
        _proposal_request(budget=ExecutionBudget(max_model_calls=5, max_tool_calls=1))
    )
    assert res_tool_cap.status == ExecutionStatus.BUDGET_EXHAUSTED

    # Expired deadline
    res_deadline = await rt_budget.execute(
        _proposal_request(
            budget=ExecutionBudget(deadline_utc=utc_now() - timedelta(seconds=1))
        )
    )
    assert res_deadline.status == ExecutionStatus.BUDGET_EXHAUSTED


async def test_runtime_stops_tool_loop_immediately_after_submit_proposal() -> None:
    """Calling submit_proposal exits Step A without spending an extra LLM round-trip."""
    fake = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"name": "generate_path", "args": {"algorithm": "astar"}, "id": "tc_1"}
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "submit_proposal",
                        "args": {
                            "candidate_id": "cand_agent_eff_1",
                            "strategy_summary": "Shortest verified A* route.",
                            "justification": "Verified 2.0 m path.",
                            "evidence_ids": ["ev_agent_eff_1"],
                            "uncertainty_notes": "",
                        },
                        "id": "tc_2",
                    }
                ],
            ),
            AIMessage(content="Should NEVER be requested after submit_proposal"),
        ]
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=_settings(),
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=fake,
                primary_provider="fake",
                primary_model_id="fake-v1",
                max_retries=0,
            )
        },
    )
    res = await runtime.execute(_proposal_request())
    assert res.status == ExecutionStatus.SUCCESS
    assert res.proposal is not None
    assert res.proposal.candidate_id == "cand_agent_eff_1"
    assert res.usage.model_calls == 2
    assert len(fake.recorded_calls) == 2
