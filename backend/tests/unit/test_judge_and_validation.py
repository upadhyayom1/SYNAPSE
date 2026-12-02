"""Unit tests for AI judge validation, bounded repair, LangChain adapter, and fallback."""

from __future__ import annotations

import json

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from app.evaluation import evaluate_candidates
from app.judge import JudgeEvaluator, LangChainJudgeModel, validate_judge_decision
from app.orchestration.ports import JudgeModelCallResult
from app.schemas.agent import ModelProfile, UsageMetrics
from app.schemas.common import ObjectiveType, utc_now
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import JudgeDecisionOutcome, JudgeRawDecision
from app.schemas.navigation import ViolationRecord
from tests.fixtures.fake_runtime import FakeJudgeModel
from tests.fixtures.scenarios import make_debate_config, make_path_result


def _setup_eval():
    cfg = make_debate_config(agent_count=3, score_tolerance=2.0)
    c1 = make_path_result(
        candidate_id="c1",
        agent_id="agent_shortest",
        objective=ObjectiveType.SHORTEST_PATH,
        distance_m=14.0,
        travel_time_s=15.0,
        turns=2,
        min_clearance_m=1.4,
        energy=14.4,
    )
    c2 = make_path_result(
        candidate_id="c2",
        agent_id="agent_safety",
        objective=ObjectiveType.SAFETY,
        distance_m=15.0,
        travel_time_s=15.5,
        turns=2,
        min_clearance_m=1.5,
        energy=15.2,
    )
    c3 = make_path_result(
        candidate_id="c3",
        agent_id="agent_fastest",
        objective=ObjectiveType.FASTEST_TRAVEL,
        distance_m=28.0,
        travel_time_s=35.0,
        turns=8,
        min_clearance_m=0.4,
        energy=30.0,
    )
    c_bad = make_path_result(
        candidate_id="c_invalid",
        agent_id="agent_shortest",
        objective=ObjectiveType.SHORTEST_PATH,
        distance_m=10.0,
        valid=False,
        violations=[ViolationRecord(code="COLLISION", message="Hit obstacle", severity="error")],
    )
    cands = {"c1": c1, "c2": c2, "c3": c3, "c_invalid": c_bad}
    evs = {
        c.verification.evidence_id: EvidenceRecord(
            evidence_id=c.verification.evidence_id,
            candidate_id=c.candidate_id,
            agent_id=c.agent_id,
            environment_revision=1,
            verification=c.verification,
            operation_id="op_j",
            created_at=utc_now(),
        )
        for c in cands.values()
        if c.verification is not None
    }
    summary = evaluate_candidates(
        cands,
        evs,
        cfg.judge,
        expected_revision=1,
        environment_summary=cfg.environment_summary,
    )
    return cfg, cands, evs, summary


@pytest.mark.parametrize("has_backup", [False, True])
async def test_judge_handles_rate_limit_within_call_and_time_budget(has_backup: bool) -> None:
    cfg, candidates, evidence, summary = _setup_eval()
    cfg.judge.model_profile = ModelProfile(
        provider="groq",
        fallback_provider="gemini" if has_backup else None,
        fallback_model_id="gemini-test" if has_backup else None,
    )
    providers = []
    backup = FakeJudgeModel()

    class RateLimitedJudge:
        async def evaluate(self, **kwargs):
            model_profile = kwargs["model_profile"]
            providers.append(model_profile.provider)
            if model_profile.provider == "groq":
                return JudgeModelCallResult(
                    decision=None, usage=UsageMetrics(model_calls=1),
                    error="Judge provider request failed (HTTP 429).", retry_after_s=300.0,
                )
            return await backup.evaluate(**kwargs)

    result = await JudgeEvaluator(RateLimitedJudge()).decide(
        config=cfg, summary=summary, candidates=candidates, evidence_store=evidence,
        messages=[], challenges=[], remaining_judge_budget=2, timeout_s=2.0,
    )
    assert result.selected_candidate_id == summary.ranked_candidates[0].candidate_id
    assert result.fallback_used is not has_backup
    assert providers == (["groq", "gemini"] if has_backup else ["groq"])
    assert result.judge_usage.fallback_used is has_backup


async def test_judge_rejects_invalid_candidate_and_repairs_or_falls_back() -> None:
    """An invalid candidate can NEVER win, even if the AI judge selects it."""
    cfg, cands, evs, summary = _setup_eval()

    model_repair_ok = FakeJudgeModel(mode="pick_invalid_excluded", repair_mode="select_top")
    verdict = await JudgeEvaluator(model_repair_ok).decide(
        config=cfg,
        summary=summary,
        candidates=cands,
        evidence_store=evs,
        messages=[],
        challenges=[],
        remaining_judge_budget=2,
        timeout_s=10.0,
    )
    assert model_repair_ok.calls_made == 2
    assert verdict.repair_attempted is True
    assert verdict.fallback_used is False
    assert verdict.selected_candidate_id == summary.ranked_candidates[0].candidate_id
    assert verdict.selected_candidate_id != "c_invalid"

    model_repair_fail = FakeJudgeModel(
        mode="pick_invalid_excluded",
        repair_mode="pick_invalid_excluded",
    )
    verdict_fb = await JudgeEvaluator(model_repair_fail).decide(
        config=cfg,
        summary=summary,
        candidates=cands,
        evidence_store=evs,
        messages=[],
        challenges=[],
        remaining_judge_budget=2,
        timeout_s=10.0,
    )
    assert model_repair_fail.calls_made == 2
    assert verdict_fb.fallback_used is True
    assert verdict_fb.degraded_ai_judgment is True
    assert verdict_fb.outcome == JudgeDecisionOutcome.SELECTED_WITH_FALLBACK
    assert verdict_fb.selected_candidate_id == summary.ranked_candidates[0].candidate_id
    assert verdict_fb.validation_errors


async def test_judge_validation_guards_evidence_tolerance_and_overrides() -> None:
    """Validate missing evidence, out-of-tolerance picks, and allowed within-tolerance overrides."""
    cfg, cands, evs, summary = _setup_eval()

    errs_ev = validate_judge_decision(
        JudgeRawDecision(
            selected_candidate_id=summary.ranked_candidates[0].candidate_id,
            rationale="Top rank.",
            constraint_satisfaction_summary="Valid.",
            key_trade_offs=["Good"],
            cited_evidence_ids=["ev_missing"],
            debate_influence_summary="None.",
        ),
        ranked_candidates=summary.ranked_candidates,
        candidates=cands,
        evidence_store=evs,
        judge_config=cfg.judge,
        expected_revision=1,
    )
    assert any("does not exist" in e for e in errs_ev)

    lowest = summary.ranked_candidates[-1]
    lowest_ver = cands[lowest.candidate_id].verification
    assert lowest_ver is not None
    errs_tol = validate_judge_decision(
        JudgeRawDecision(
            selected_candidate_id=lowest.candidate_id,
            rationale="Pick worst.",
            constraint_satisfaction_summary="Valid.",
            key_trade_offs=["Tradeoff"],
            cited_evidence_ids=[lowest_ver.evidence_id],
            debate_influence_summary="None.",
            override_justification="Preferring worst.",
        ),
        ranked_candidates=summary.ranked_candidates,
        candidates=cands,
        evidence_store=evs,
        judge_config=cfg.judge,
        expected_revision=1,
    )
    assert any("exceeding tolerance" in e for e in errs_tol)

    second = summary.ranked_candidates[1]
    assert (
        summary.ranked_candidates[0].total_score - second.total_score
    ) <= cfg.judge.score_tolerance
    model_second = FakeJudgeModel(mode="select_second_within_tolerance")
    verdict_2 = await JudgeEvaluator(model_second).decide(
        config=cfg,
        summary=summary,
        candidates=cands,
        evidence_store=evs,
        messages=[],
        challenges=[],
        remaining_judge_budget=2,
        timeout_s=10.0,
    )
    assert verdict_2.outcome == JudgeDecisionOutcome.SELECTED
    assert verdict_2.selected_candidate_id == second.candidate_id
    assert verdict_2.selection_policy_used == "ai_judge_override_within_tolerance"


async def test_langchain_judge_model_adapter_with_fake_chat_model() -> None:
    """Verify LangChainJudgeModel wraps BaseChatModel and extracts usage metadata."""
    cfg, cands, evs, summary = _setup_eval()
    top = summary.ranked_candidates[0]
    top_ver = cands[top.candidate_id].verification
    assert top_ver is not None
    ev_id = top_ver.evidence_id

    payload = json.dumps(
        {
            "selectedCandidateId": top.candidate_id,
            "rationale": "Selected top verified path via LangChain BaseChatModel adapter.",
            "constraintSatisfactionSummary": "All constraints verified.",
            "keyTradeOffs": ["Balanced distance and clearance."],
            "rejectedAlternatives": [],
            "citedEvidenceIds": [ev_id],
            "citedClaims": [],
            "debateInfluencedOutcome": False,
            "debateInfluenceSummary": "Confirmed deterministic #1 ranking.",
        }
    )
    fake_chat = GenericFakeChatModel(
        messages=iter(
            [
                AIMessage(
                    content=payload,
                    usage_metadata={"input_tokens": 111, "output_tokens": 44, "total_tokens": 155},
                )
            ]
        )
    )
    adapter = LangChainJudgeModel(fake_chat)
    verdict = await JudgeEvaluator(adapter).decide(
        config=cfg,
        summary=summary,
        candidates=cands,
        evidence_store=evs,
        messages=[],
        challenges=[],
        remaining_judge_budget=2,
        timeout_s=10.0,
    )
    assert verdict.outcome == JudgeDecisionOutcome.SELECTED
    assert verdict.selected_candidate_id == top.candidate_id
    assert verdict.judge_usage.tokens_available is True
    assert verdict.judge_usage.total_tokens == 155
