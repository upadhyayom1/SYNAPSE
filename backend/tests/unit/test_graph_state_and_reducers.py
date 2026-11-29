"""Unit tests for DebateConfig validation, LangGraph reducers, state invariants, and budgets."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pydantic import ValidationError

from app.orchestration.budgets import (
    make_operation_id,
    reconcile_operation_usage,
    reserve_phase_allocations,
)
from app.orchestration.reducers import (
    StateConflictError,
    merge_append_messages,
    merge_challenges,
    merge_immutable_dict,
    merge_interventions,
)
from app.orchestration.validation import validate_debate_config_runtime
from app.schemas.agent import (
    Argument,
    ArgumentType,
    ChallengeRecord,
    DebatePhase,
    ResourceUsage,
)
from app.schemas.common import utc_now
from app.schemas.debate import BudgetLedger, DebateConfig, ExecutionBudgets
from app.schemas.judge import JudgeConfig, JudgeWeights
from app.schemas.navigation import ObjectiveType
from tests.fixtures.scenarios import (
    make_agents,
    make_debate_config,
    make_environment,
    make_mission,
    make_robot,
)


def test_dynamic_agent_counts_and_invalid_configurations() -> None:
    """Support 2..8 agents and reject invalid counts, duplicate IDs, and bad revisions."""
    for count in (2, 3, 5, 8):
        cfg = make_debate_config(agent_count=count)
        errors, _warnings = validate_debate_config_runtime(cfg)
        assert errors == []
        assert len(cfg.agents) == count

    env = make_environment()
    robot = make_robot()
    mission = make_mission(env)

    # Single agent disallowed in competitive debate
    with pytest.raises(ValidationError, match="within"):
        DebateConfig(
            session_id="s_bad_1",
            environment=env,
            robot=robot,
            mission=mission,
            agents=make_agents(1),
        )

    # Duplicate agent IDs rejected
    dup_agents = make_agents(2)
    dup_agents[1] = dup_agents[1].model_copy(update={"agent_id": dup_agents[0].agent_id})
    with pytest.raises(ValidationError, match="unique"):
        DebateConfig(
            session_id="s_dup",
            environment=env,
            robot=robot,
            mission=mission,
            agents=dup_agents,
        )

    # Revision mismatch rejected
    bad_mission = mission.model_copy(update={"environment_revision": 99})
    with pytest.raises(ValidationError, match="environment_revision"):
        DebateConfig(
            session_id="s_rev",
            environment=env,
            robot=robot,
            mission=bad_mission,
            agents=make_agents(2),
        )

    # Zero total judge weights rejected
    with pytest.raises(ValidationError, match="positive total"):
        JudgeWeights(
            distance_m=0.0,
            travel_time_s=0.0,
            turns=0.0,
            min_clearance_m=0.0,
            energy=0.0,
            compute_ms=0.0,
        )


def test_duplicate_objectives_allowed_with_warning() -> None:
    """Duplicate agent objectives are allowed and surface a diversity warning."""
    cfg = make_debate_config(agent_count=2)
    same_obj_agents = [
        cfg.agents[0].model_copy(update={"objective": ObjectiveType.SHORTEST_PATH}),
        cfg.agents[1].model_copy(update={"objective": ObjectiveType.SHORTEST_PATH}),
    ]
    cfg_same = cfg.model_copy(update={"agents": same_obj_agents})
    errors, warnings = validate_debate_config_runtime(cfg_same)
    assert errors == []
    assert any("same objective" in w for w in warnings)


def test_reducers_idempotency_and_conflict_rejection() -> None:
    """Keyed reducers must be idempotent on identical retries and reject conflicting payloads."""
    rec_a = {"candidate_id": "c1", "val": 10}
    merged = merge_immutable_dict({}, {"c1": rec_a})
    assert merge_immutable_dict(merged, {"c1": rec_a}) == {"c1": rec_a}

    with pytest.raises(StateConflictError):
        merge_immutable_dict(merged, {"c1": {"candidate_id": "c1", "val": 99}})


def test_message_reducer_deduplication_conflict_and_deterministic_ordering() -> None:
    """Append-only message reducer orders deterministically regardless of insertion order."""
    m2 = Argument(
        message_id="m2",
        round=1,
        phase=DebatePhase.REBUTTAL,
        speaker_id="b",
        type=ArgumentType.REBUTTAL,
        summary="Rebuttal",
        environment_revision=1,
        sequence=2,
    ).model_dump(mode="json")
    m1 = Argument(
        message_id="m1",
        round=1,
        phase=DebatePhase.ARGUMENT,
        speaker_id="a",
        type=ArgumentType.ARGUMENT,
        summary="Argument",
        environment_revision=1,
        sequence=1,
    ).model_dump(mode="json")

    # Insert out of order
    ordered = merge_append_messages([m2], [m1])
    assert [m["message_id"] for m in ordered] == ["m1", "m2"]

    # Idempotent replay
    assert merge_append_messages(ordered, [m1]) == ordered

    # Conflict rejected
    m1_bad = dict(m1, summary="Tampered argument")
    with pytest.raises(StateConflictError):
        merge_append_messages(ordered, [m1_bad])


def test_challenge_and_intervention_reducers_protect_immutable_fields() -> None:
    """Challenge and intervention reducers allow lifecycle transitions but reject mutation."""
    ch = ChallengeRecord(
        challenge_id="ch_1",
        round=1,
        challenger_agent_id="a1",
        target_agent_id="a2",
        explanation="Check clearance",
        environment_revision=1,
    ).model_dump(mode="json")
    ch_resolved = dict(ch, status="resolved", response_message_id="m_reb")

    merged = merge_challenges({"ch_1": ch}, {"ch_1": ch_resolved})
    assert merged["ch_1"]["status"] == "resolved"

    with pytest.raises(StateConflictError):
        merge_challenges(merged, {"ch_1": dict(ch_resolved, explanation="Altered")})

    iv_def = {
        "intervention_id": "iv1",
        "user_id": "u1",
        "type": "select_eligible_candidate",
        "target_candidate_id": "c1",
        "reason": "Prefer safety",
        "status": "deferred",
    }
    iv_acc = dict(iv_def, status="accepted")
    iv_merged = merge_interventions([iv_def], [iv_acc])
    assert iv_merged[0]["status"] == "accepted"

    with pytest.raises(StateConflictError):
        merge_interventions(iv_merged, [dict(iv_acc, status="rejected")])


def test_budget_reservation_single_reconciliation_and_missing_tokens() -> None:
    """Reservations protect judge budget, reconcile once per op ID, and never invent tokens."""
    budgets = ExecutionBudgets(
        max_total_model_calls=6,
        max_total_tool_calls=10,
        max_agent_model_calls=4,
        max_agent_tool_calls=5,
        max_judge_calls=2,
    )
    ledger = BudgetLedger()
    op1 = make_operation_id("s1", 1, DebatePhase.PROPOSAL, 0, "a1")
    op2 = make_operation_id("s1", 1, DebatePhase.PROPOSAL, 0, "a2")
    op3 = make_operation_id("s1", 1, DebatePhase.PROPOSAL, 0, "a3")

    # Non-judge available = 6 - 2 = 4; requesting 2 each only grants op1 and op2
    ledger, allocs, rejected = reserve_phase_allocations(
        ledger,
        budgets,
        [(op1, "a1", 2, 2, 0), (op2, "a2", 2, 2, 0), (op3, "a3", 2, 2, 0)],
        timeout_s=5.0,
        reserve_judge_calls=True,
    )
    assert set(allocs.keys()) == {op1, op2}
    assert len(rejected) == 1
    assert ledger.reserved_model_calls == 4

    # Reconcile op1 with unavailable tokens -> tokens remain None / False
    u1 = ResourceUsage(model_calls=1, tool_calls=1, tokens_available=False)
    ledger = reconcile_operation_usage(ledger, operation_id=op1, agent_id="a1", usage=u1)
    assert ledger.consumed_model_calls == 1
    assert ledger.reserved_model_calls == 2
    assert ledger.tokens_available is False
    assert ledger.consumed_total_tokens is None

    # Replaying reconciliation for same op1 is idempotent
    ledger_replay = reconcile_operation_usage(ledger, operation_id=op1, agent_id="a1", usage=u1)
    assert ledger_replay.consumed_model_calls == 1
    assert ledger_replay.reconciled_operations == [op1]

    # Insufficient total budget rejected at runtime config check
    bad_cfg = make_debate_config(
        agent_count=3,
        budgets=ExecutionBudgets(
            max_total_model_calls=3,
            max_agent_model_calls=3,
            max_judge_calls=2,
        ),
    )
    errs, _ = validate_debate_config_runtime(bad_cfg)
    assert any("max_total_model_calls" in e for e in errs)
    _ = (utc_now() + timedelta(seconds=1), JudgeConfig())
