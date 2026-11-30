"""Opt-in real-provider smoke test for LangChainJudgeModel (skipped by default in CI)."""

from __future__ import annotations

import os

import pytest

from app.evaluation import evaluate_candidates
from app.judge import JudgeEvaluator, LangChainJudgeModel
from app.schemas.agent import ModelProfile
from app.schemas.common import ObjectiveType, utc_now
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import JudgeDecisionOutcome
from tests.fixtures.scenarios import make_debate_config, make_path_result

RUN_REAL_LLM = os.environ.get("ROBODEBATE_RUN_REAL_LLM_TESTS") == "1"


@pytest.mark.skipif(
    not RUN_REAL_LLM,
    reason="Opt-in real LLM smoke test disabled (set ROBODEBATE_RUN_REAL_LLM_TESTS=1 to enable).",
)
async def test_real_provider_judge_smoke() -> None:
    """Bounded real-provider judge evaluation smoke test when explicitly enabled."""
    groq_key = os.environ.get("GROQ_API_KEY")
    if not groq_key:
        pytest.skip("GROQ_API_KEY not configured for real-provider smoke test.")

    try:
        from langchain_groq import ChatGroq  # type: ignore[import-not-found]
    except ImportError:
        pytest.skip("langchain-groq is not installed yet (owned by Member 1).")

    model_id = os.environ.get("LLM_MODEL_ID", "openai/gpt-oss-120b")
    chat_model = ChatGroq(model=model_id, temperature=0.0, timeout=20.0, max_tokens=1024)

    cfg = make_debate_config(session_id="real_smoke_01", agent_count=2)
    cfg.judge.model_profile = ModelProfile(provider="groq", model_id=model_id)
    c1 = make_path_result(
        candidate_id="c1",
        agent_id="agent_shortest",
        objective=ObjectiveType.SHORTEST_PATH,
        distance_m=14.0,
        min_clearance_m=1.2,
    )
    c2 = make_path_result(
        candidate_id="c2",
        agent_id="agent_safety",
        objective=ObjectiveType.SAFETY,
        distance_m=19.0,
        min_clearance_m=1.6,
    )
    cands = {"c1": c1, "c2": c2}
    evs = {
        c.verification.evidence_id: EvidenceRecord(
            evidence_id=c.verification.evidence_id,
            candidate_id=c.candidate_id,
            agent_id=c.agent_id,
            environment_revision=1,
            verification=c.verification,
            operation_id="op_smoke",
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
    verdict = await JudgeEvaluator(LangChainJudgeModel(chat_model)).decide(
        config=cfg,
        summary=summary,
        candidates=cands,
        evidence_store=evs,
        messages=[],
        challenges=[],
        remaining_judge_budget=2,
        timeout_s=20.0,
    )
    assert verdict.outcome == JudgeDecisionOutcome.SELECTED, verdict.fallback_reason
    assert verdict.selected_candidate_id in {"c1", "c2"}
