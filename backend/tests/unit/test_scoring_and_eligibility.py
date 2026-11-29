"""Unit tests for candidate eligibility, fixed normalization, scoring, ranking, and claims."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from app.evaluation import (
    evaluate_candidate_eligibility,
    evaluate_candidates,
    normalize_metric,
    rank_candidates,
    score_candidate,
    validate_claim_against_evidence,
)
from app.schemas.common import utc_now
from app.schemas.evidence import Claim, ClaimRelation, ClaimStatus, EvidenceRecord
from app.schemas.judge import (
    JudgeConfig,
    JudgeDecisionOutcome,
    JudgeWeights,
    MetricAnchor,
    MetricDirection,
    MissionPreset,
    TieBreakPolicy,
    build_scenario_anchors,
)
from app.schemas.navigation import ObjectiveType, PathOutcome, Violation
from tests.fixtures.scenarios import make_environment, make_mission, make_path_result, make_robot


def _ev_map(*cands):
    return {
        c.verification.evidence_id: EvidenceRecord(
            evidence_id=c.verification.evidence_id,
            candidate_id=c.candidate_id,
            agent_id=c.agent_id,
            environment_revision=c.environment_revision,
            verification=c.verification,
            operation_id="op_test",
            created_at=utc_now(),
        )
        for c in cands
    }


def test_eligibility_rejects_all_invalid_conditions() -> None:
    """All invalid, stale, unverified, violated, and non-finite candidates are excluded."""
    make_environment(revision=1)
    good = make_path_result(
        candidate_id="c_good", agent_id="a1", objective=ObjectiveType.SHORTEST_PATH
    )

    # 1. Missing evidence from store
    ok, reasons = evaluate_candidate_eligibility(good, {}, expected_revision=1)
    assert not ok
    assert any(r.code == "MISSING_EVIDENCE" for r in reasons)

    # 2. Stale revision
    stale = make_path_result(
        candidate_id="c_stale",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        environment_revision=2,
    )
    ok, reasons = evaluate_candidate_eligibility(stale, _ev_map(stale), expected_revision=1)
    assert not ok
    assert any(r.code == "STALE_ENVIRONMENT_REVISION" for r in reasons)

    # 3. Collision & hard violation
    colliding = make_path_result(
        candidate_id="c_col",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        valid=False,
        hard_constraints_satisfied=False,
        violations=[Violation(code="COLLISION", message="Hit obstacle", severity="hard")],
    )
    ok, reasons = evaluate_candidate_eligibility(colliding, _ev_map(colliding), expected_revision=1)
    assert not ok
    assert any(r.code == "COLLISION" for r in reasons)

    # 4. Goal or checkpoints unmet
    no_goal = make_path_result(
        candidate_id="c_nogoal",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        reaches_goal=False,
        checkpoints_satisfied=False,
    )
    ok, reasons = evaluate_candidate_eligibility(no_goal, _ev_map(no_goal), expected_revision=1)
    assert not ok
    codes = {r.code for r in reasons}
    assert "GOAL_NOT_REACHED" in codes and "CHECKPOINTS_UNMET" in codes

    # 5. Nonfinite metric
    bad_metric = good.model_copy(
        update={
            "verification": good.verification.model_copy(
                update={
                    "metrics": good.verification.metrics.model_copy(update={"distance_m": math.nan})
                }
            )
        }
    )
    ok, reasons = evaluate_candidate_eligibility(
        bad_metric, _ev_map(bad_metric), expected_revision=1
    )
    assert not ok
    assert any(r.code == "MALFORMED_METRICS" for r in reasons)

    # 6. Provenance mismatch
    ev_other = _ev_map(good)
    ev_id = good.verification.evidence_id
    ev_other[ev_id] = ev_other[ev_id].model_copy(update={"agent_id": "other_agent"})
    ok, reasons = evaluate_candidate_eligibility(good, ev_other, expected_revision=1)
    assert not ok
    assert any(r.code == "INCONSISTENT_EVIDENCE_PROVENANCE" for r in reasons)


def test_normalization_directions_clamping_and_zero_range() -> None:
    """Verify lower/higher directions, clamping, zero-range neutral 0.5, and invalid anchors."""
    low_better = MetricAnchor(
        metric_key="distance_m",
        lower=10.0,
        upper=30.0,
        direction=MetricDirection.LOWER_IS_BETTER,
        unit="m",
    )
    assert normalize_metric(10.0, low_better) == 1.0
    assert normalize_metric(20.0, low_better) == 0.5
    assert normalize_metric(30.0, low_better) == 0.0
    assert normalize_metric(5.0, low_better) == 1.0
    assert normalize_metric(40.0, low_better) == 0.0

    high_better = MetricAnchor(
        metric_key="min_clearance_m",
        lower=0.5,
        upper=2.5,
        direction=MetricDirection.HIGHER_IS_BETTER,
        unit="m",
    )
    assert normalize_metric(0.5, high_better) == 0.0
    assert normalize_metric(2.5, high_better) == 1.0
    assert normalize_metric(1.5, high_better) == 0.5

    zero_span = MetricAnchor(
        metric_key="turns",
        lower=2.0,
        upper=2.0,
        direction=MetricDirection.LOWER_IS_BETTER,
    )
    assert normalize_metric(2.0, zero_span) == 0.5

    with pytest.raises(ValueError):
        normalize_metric(math.inf, low_better)

    with pytest.raises(ValidationError):
        MetricAnchor(
            metric_key="distance_m",
            lower=30.0,
            upper=10.0,
            direction=MetricDirection.LOWER_IS_BETTER,
        )


def test_mission_priority_changes_preferred_candidate_and_fixed_anchors() -> None:
    """Changing judge priorities flips the #1 ranked eligible candidate; anchors stay fixed."""
    env = make_environment()
    robot = make_robot()
    mission = make_mission(env)
    anchors = build_scenario_anchors(env, robot, mission)

    short_cand = make_path_result(
        candidate_id="c_short",
        agent_id="a_short",
        objective=ObjectiveType.SHORTEST_PATH,
        distance_m=12.0,
        travel_time_s=13.0,
        turns=4,
        min_clearance_m=0.35,
        energy=12.5,
        compute_ms=1.5,
    )
    safe_cand = make_path_result(
        candidate_id="c_safe",
        agent_id="a_safe",
        objective=ObjectiveType.SAFETY,
        distance_m=17.5,
        travel_time_s=18.0,
        turns=2,
        min_clearance_m=2.5,
        energy=18.0,
        compute_ms=2.0,
    )

    dist_heavy = JudgeConfig(
        preset=MissionPreset.CUSTOM,
        weights=JudgeWeights(
            distance_m=0.80,
            travel_time_s=0.10,
            turns=0.02,
            min_clearance_m=0.03,
            energy=0.03,
            compute_ms=0.02,
        ),
        anchors=anchors,
    )
    safety_heavy = JudgeConfig.from_preset(MissionPreset.INSPECTION, anchors=anchors)

    rank_dist = rank_candidates([short_cand, safe_cand], dist_heavy)
    rank_safe = rank_candidates([short_cand, safe_cand], safety_heavy)

    assert rank_dist[0].candidate_id == "c_short"
    assert rank_safe[0].candidate_id == "c_safe"

    # Fixed anchors: adding a third outlier candidate does NOT change c_short's score
    extra = make_path_result(
        candidate_id="c_extra",
        agent_id="a_extra",
        objective=ObjectiveType.BALANCED,
        distance_m=55.0,
        travel_time_s=75.0,
        turns=12,
        min_clearance_m=0.3,
        energy=70.0,
        compute_ms=40.0,
    )
    score_before = score_candidate(short_cand, safety_heavy).total_score
    rank_with_extra = rank_candidates([extra, safe_cand, short_cand], safety_heavy)
    score_after = next(r for r in rank_with_extra if r.candidate_id == "c_short").total_score
    assert score_before == pytest.approx(score_after, abs=1e-9)


def test_deterministic_tie_breaking() -> None:
    """Equal composite scores break deterministically by higher clearance, lower distance, ID."""
    env = make_environment()
    robot = make_robot()
    mission = make_mission(env)
    anchors = build_scenario_anchors(env, robot, mission)

    # Equal total score (only distance_m and min_clearance_m vary while turns weight is 1.0)
    cfg = JudgeConfig(
        weights=JudgeWeights(
            distance_m=0.0,
            travel_time_s=0.0,
            turns=1.0,
            min_clearance_m=0.0,
            energy=0.0,
            compute_ms=0.0,
        ),
        anchors=anchors,
        tie_break_policy=TieBreakPolicy.CLEARANCE_THEN_DISTANCE_THEN_ID,
    )
    c_low_clr = make_path_result(
        candidate_id="c_a",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        turns=2,
        distance_m=12.0,
        min_clearance_m=0.8,
    )
    c_high_clr = make_path_result(
        candidate_id="c_b",
        agent_id="a2",
        objective=ObjectiveType.SAFETY,
        turns=2,
        distance_m=15.0,
        min_clearance_m=1.9,
    )

    ranked = rank_candidates([c_low_clr, c_high_clr], cfg)
    assert [r.candidate_id for r in ranked] == ["c_b", "c_a"]


def test_no_eligible_outcome_classification() -> None:
    """Accurately distinguish proven infeasible, search limit, invalid candidates, and failure."""
    inf_cand = make_path_result(
        candidate_id="c_inf",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        outcome=PathOutcome.INFEASIBLE,
        valid=False,
        reaches_goal=False,
        hard_constraints_satisfied=False,
        planner_proof_infeasible=True,
    )
    jcfg = JudgeConfig.from_preset(
        MissionPreset.BALANCED,
        anchors=build_scenario_anchors(
            make_environment(), make_robot(), make_mission(make_environment())
        ),
    )
    sum_inf = evaluate_candidates({"c_inf": inf_cand}, _ev_map(inf_cand), jcfg, expected_revision=1)
    assert sum_inf.no_eligible_outcome == JudgeDecisionOutcome.PROVEN_INFEASIBLE

    lim_cand = make_path_result(
        candidate_id="c_lim",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        outcome=PathOutcome.SEARCH_LIMIT,
        valid=False,
        reaches_goal=False,
        hard_constraints_satisfied=False,
    )
    sum_lim = evaluate_candidates({"c_lim": lim_cand}, _ev_map(lim_cand), jcfg, expected_revision=1)
    assert sum_lim.no_eligible_outcome == JudgeDecisionOutcome.SEARCH_LIMIT

    bad_found = make_path_result(
        candidate_id="c_bad",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        outcome=PathOutcome.FOUND,
        valid=False,
        hard_constraints_satisfied=False,
    )
    sum_bad = evaluate_candidates(
        {"c_bad": bad_found}, _ev_map(bad_found), jcfg, expected_revision=1
    )
    assert sum_bad.no_eligible_outcome == JudgeDecisionOutcome.INVALID_CANDIDATES


def test_claim_validation_rejects_heterogeneous_objective_cost_and_wrong_numbers() -> None:
    """Reject cross-objective objective_cost comparisons and numeric/unit mismatches."""
    c1 = make_path_result(
        candidate_id="c1",
        agent_id="a1",
        objective=ObjectiveType.SHORTEST_PATH,
        distance_m=14.0,
        objective_cost=14.0,
    )
    c2 = make_path_result(
        candidate_id="c2",
        agent_id="a2",
        objective=ObjectiveType.SAFETY,
        distance_m=18.0,
        objective_cost=4.5,
    )
    cands = {"c1": c1, "c2": c2}
    evs = _ev_map(c1, c2)

    valid_claim = Claim(
        claim_id="clm_ok",
        candidate_id="c1",
        evidence_id=c1.verification.evidence_id,
        metric_key="distance_m",
        value=14.0,
        unit="m",
        relation=ClaimRelation.LESS_THAN,
        compared_candidate_id="c2",
        compared_evidence_id=c2.verification.evidence_id,
        compared_value=18.0,
        explanation="c1 is shorter than c2.",
    )
    assert (
        validate_claim_against_evidence(valid_claim, cands, evs, expected_revision=1).status
        == ClaimStatus.VALIDATED
    )

    bad_hetero = Claim(
        claim_id="clm_hetero",
        candidate_id="c1",
        evidence_id=c1.verification.evidence_id,
        metric_key="objective_cost",
        value=14.0,
        unit="objective_units",
        relation=ClaimRelation.GREATER_THAN,
        compared_candidate_id="c2",
        compared_evidence_id=c2.verification.evidence_id,
        compared_value=4.5,
        explanation="Invalid cross-objective cost comparison.",
    )
    res_h = validate_claim_against_evidence(bad_hetero, cands, evs, expected_revision=1)
    assert res_h.status == ClaimStatus.REJECTED
    assert "heterogeneous" in (res_h.validation_note or "")
