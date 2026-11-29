"""Unit tests for Stage 9 evidence validation, unit/value checks, and trace auditing."""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage

from app.agents.evidence import EvidenceValidator
from app.agents.provider import FakeChatModel, LLMProviderClient
from app.agents.runtime import BoundedAgentRuntime
from app.core.config import Settings
from app.schemas import (
    AgentConfig,
    AgentPhaseRequest,
    Claim,
    DebatePhase,
    ExecutionStatus,
    GridPoint,
    ObjectiveType,
    PathResultAdapter,
    PathSearchStatus,
    PlannerType,
    VerificationResultAdapter,
    VerifiedMetrics,
)
from app.tools.context import ToolExecutionContext
from tests.unit.test_tools import FakeNavigationPort


def _make_context(phase: DebatePhase = DebatePhase.CHALLENGE) -> ToolExecutionContext:
    cfg = AgentConfig(
        agent_id="agent_eff",
        name="Efficiency Agent",
        objective=ObjectiveType.SHORTEST_PATH,
    )
    own_ver = VerificationResultAdapter(
        evidence_id="ev_eff",
        valid=True,
        environment_revision=1,
        metrics=VerifiedMetrics(
            distance_m=10.0,
            turns=2,
            travel_time_s=10.5,
            energy=12.0,
            min_clearance_m=1.0,
            objective_cost=10.0,
            nodes_expanded=30,
            compute_ms=0.6,
        ),
    )
    own_cand = PathResultAdapter(
        candidate_id="cand_eff",
        agent_id="agent_eff",
        revision=1,
        environment_revision=1,
        algorithm=PlannerType.ASTAR,
        objective=ObjectiveType.SHORTEST_PATH,
        status=PathSearchStatus.FOUND,
        path=[GridPoint(row=0, col=0), GridPoint(row=0, col=1)],
        verification=own_ver,
    )
    comp_ver = VerificationResultAdapter(
        evidence_id="ev_safe",
        valid=True,
        environment_revision=1,
        metrics=VerifiedMetrics(
            distance_m=14.0,
            turns=4,
            travel_time_s=15.0,
            energy=16.0,
            min_clearance_m=2.5,
            objective_cost=14.0,
            nodes_expanded=45,
            compute_ms=0.9,
        ),
    )
    comp_cand = PathResultAdapter(
        candidate_id="cand_safe",
        agent_id="agent_safe",
        revision=1,
        environment_revision=1,
        algorithm=PlannerType.RISK_ASTAR,
        objective=ObjectiveType.SAFETY,
        status=PathSearchStatus.FOUND,
        path=[GridPoint(row=0, col=0), GridPoint(row=1, col=0)],
        verification=comp_ver,
    )
    req = AgentPhaseRequest(
        session_id="sess_ev",
        round_number=1,
        phase=phase,
        environment_revision=1,
        agent_config=cfg,
        own_candidates=[own_cand],
        public_candidates=[comp_cand],
    )
    return ToolExecutionContext.from_request(req, navigation=FakeNavigationPort())


def test_evidence_validator_accepts_accurate_claims_and_normalizes_aliases() -> None:
    """Valid evidence-backed claims pass with normalized canonical metric names and units."""
    validator = EvidenceValidator()
    ctx = _make_context(DebatePhase.CHALLENGE)

    valid_claim = Claim(
        target_candidate_id="cand_eff",
        environment_revision=1,
        metric_name="distanceM",
        claimed_value=10.0005,
        unit="meters",
        statement="Distance is 10 m.",
        evidence_id="ev_eff",
    )
    checked, rej = validator.validate_claim(valid_claim, ctx=ctx)
    assert rej is None
    assert checked.verified is True
    assert checked.metric_name == "distance_m"
    assert checked.unit == "m"


def test_evidence_validator_rejects_stale_mismatched_unit_and_ownership_violations() -> None:
    """Stale revisions, numerical mismatches, unit errors, and wrong owners are flagged."""
    validator = EvidenceValidator()
    ctx = _make_context(DebatePhase.CHALLENGE)

    # 1. Stale revision
    stale, rej_stale = validator.validate_claim(
        Claim(
            target_candidate_id="cand_eff",
            environment_revision=99,
            metric_name="distance_m",
            claimed_value=10.0,
            unit="m",
            statement="Stale.",
            evidence_id="ev_eff",
        ),
        ctx=ctx,
    )
    assert stale.verified is False and rej_stale is not None
    assert rej_stale.reason_code == "STALE_REVISION"

    # 2. Numerical mismatch
    mismatch, rej_num = validator.validate_claim(
        Claim(
            target_candidate_id="cand_eff",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=3.0,
            unit="m",
            statement="Fabricated shorter distance.",
            evidence_id="ev_eff",
        ),
        ctx=ctx,
    )
    assert mismatch.verified is False and rej_num is not None
    assert rej_num.reason_code == "NUMERICAL_MISMATCH"

    # 3. Unit mismatch
    bad_unit, rej_unit = validator.validate_claim(
        Claim(
            target_candidate_id="cand_eff",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=10.0,
            unit="s",
            statement="Wrong unit.",
            evidence_id="ev_eff",
        ),
        ctx=ctx,
    )
    assert bad_unit.verified is False and rej_unit is not None
    assert rej_unit.reason_code == "UNIT_MISMATCH"

    # 4. Evidence attached to wrong candidate
    wrong_ev, rej_ev = validator.validate_claim(
        Claim(
            target_candidate_id="cand_eff",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=14.0,
            unit="m",
            statement="Cross-wired evidence.",
            evidence_id="ev_safe",
        ),
        ctx=ctx,
    )
    assert wrong_ev.verified is False and rej_ev is not None
    assert rej_ev.reason_code == "EVIDENCE_CANDIDATE_MISMATCH"

    # 5. Cross-agent evidence & candidate in PROPOSAL phase rejected
    prop_ctx = _make_context(DebatePhase.PROPOSAL)
    _, rej_iso = validator.validate_claim(
        Claim(
            target_candidate_id="cand_safe",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=14.0,
            unit="m",
            statement="Competitor peek.",
            evidence_id="ev_safe",
        ),
        ctx=prop_ctx,
    )
    assert rej_iso is not None
    assert rej_iso.reason_code == "UNKNOWN_EVIDENCE"

    _, rej_scope = validator.validate_claim(
        Claim(
            target_candidate_id="cand_safe",
            environment_revision=1,
            metric_name="distance_m",
            claimed_value=14.0,
            unit="m",
            statement="Competitor candidate peek using own evidence.",
            evidence_id="ev_eff",
        ),
        ctx=prop_ctx,
    )
    assert rej_scope is not None
    assert rej_scope.reason_code == "INVALID_CANDIDATE_SCOPE"


async def test_runtime_records_rejected_claims_and_strips_bogus_evidence_ids() -> None:
    """Runtime surfaces rejected claims on AgentExecutionTrace and drops bogus evidence IDs."""
    fake = FakeChatModel(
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
                        "noCandidate": False,
                        "candidateId": "cand_agent_eff_1",
                        "strategySummary": "A* path.",
                        "justification": "Claims distance 999 m with bogus evidence.",
                        "claims": [
                            {
                                "targetCandidateId": "cand_agent_eff_1",
                                "environmentRevision": 1,
                                "metricName": "distance_m",
                                "claimedValue": 999.0,
                                "unit": "m",
                                "statement": "Exaggerated claim.",
                                "evidenceId": "ev_agent_eff_1",
                            }
                        ],
                        "evidenceIds": ["ev_agent_eff_1", "ev_hallucinated"],
                    }
                )
            ),
        ]
    )
    runtime = BoundedAgentRuntime(
        navigation=FakeNavigationPort(),
        settings=Settings(_env_file=None),  # type: ignore[arg-type]
        provider_overrides={
            "agent_eff": LLMProviderClient(
                primary_model=fake,
                primary_provider="fake",
                primary_model_id="fake",
                max_retries=0,
            )
        },
    )

    res = await runtime.execute(
        AgentPhaseRequest(
            session_id="sess_ev_rt",
            round_number=1,
            phase=DebatePhase.PROPOSAL,
            environment_revision=1,
            agent_config=AgentConfig(
                agent_id="agent_eff",
                name="Efficiency Agent",
                objective=ObjectiveType.SHORTEST_PATH,
            ),
        )
    )
    assert res.status == ExecutionStatus.SUCCESS
    assert res.proposal is not None
    assert res.proposal.evidence_ids == ["ev_agent_eff_1"]
    assert res.proposal.claims[0].verified is False
    assert len(res.trace.rejected_claims) == 2
    codes = {r.reason_code for r in res.trace.rejected_claims}
    assert codes == {"NUMERICAL_MISMATCH", "UNKNOWN_EVIDENCE_REF"}
