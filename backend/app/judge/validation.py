"""Programmatic validation guard for AI judge structured decisions."""

from __future__ import annotations

from app.evaluation.claims import validate_claim_against_evidence
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import (
    CandidateScoreBreakdown,
    JudgeConfig,
    JudgeRawDecision,
)
from app.schemas.navigation import PathResultAdapter


def validate_judge_decision(
    raw: JudgeRawDecision,
    *,
    ranked_candidates: list[CandidateScoreBreakdown],
    candidates: dict[str, PathResultAdapter],
    evidence_store: dict[str, EvidenceRecord],
    judge_config: JudgeConfig,
    expected_revision: int,
) -> list[str]:
    """
    Validate an AI JudgeRawDecision against deterministic eligibility, evidence, and policy rules.

    Returns a list of human-readable validation errors (empty list means valid).
    """
    errors: list[str] = []

    if not ranked_candidates:
        errors.append("No eligible ranked candidates exist for selection.")
        return errors

    ranked_by_id = {item.candidate_id: item for item in ranked_candidates}
    top_ranked = ranked_candidates[0]

    selected_breakdown = ranked_by_id.get(raw.selected_candidate_id)
    if selected_breakdown is None:
        if raw.selected_candidate_id in candidates:
            errors.append(
                f"Selected candidate '{raw.selected_candidate_id}' is ineligible/excluded "
                "and cannot win."
            )
        else:
            errors.append(f"Selected candidate '{raw.selected_candidate_id}' does not exist.")
        return errors

    selected_candidate = candidates.get(raw.selected_candidate_id)
    if selected_candidate is None:
        errors.append(
            f"Selected candidate '{raw.selected_candidate_id}' missing from candidate store."
        )
        return errors

    if selected_candidate.environment_revision != expected_revision:
        errors.append(
            f"Selected candidate '{raw.selected_candidate_id}' has stale revision "
            f"{selected_candidate.environment_revision} != {expected_revision}."
        )

    score_gap = top_ranked.total_score - selected_breakdown.total_score
    if score_gap > judge_config.score_tolerance + 1e-9:
        errors.append(
            f"Selected candidate '{raw.selected_candidate_id}' score "
            f"({selected_breakdown.total_score:.2f}) trails top candidate "
            f"'{top_ranked.candidate_id}' ({top_ranked.total_score:.2f}) by "
            f"{score_gap:.2f}, exceeding tolerance {judge_config.score_tolerance:.2f}."
        )

    if (
        raw.selected_candidate_id != top_ranked.candidate_id
        and (not raw.override_justification or not raw.override_justification.strip())
    ):
        errors.append(
            "Selecting a lower-ranked candidate within tolerance requires an explicit "
            "evidence-backed override_justification."
        )

    if not raw.cited_evidence_ids:
        errors.append("Judge decision must cite at least one verified evidenceId.")
    else:
        for ev_id in raw.cited_evidence_ids:
            ev_rec = evidence_store.get(ev_id)
            if ev_rec is None:
                errors.append(f"Cited evidenceId '{ev_id}' does not exist.")
            elif ev_rec.environment_revision != expected_revision:
                errors.append(
                    f"Cited evidenceId '{ev_id}' belongs to stale revision "
                    f"{ev_rec.environment_revision}."
                )

        if selected_candidate.verification is None:
            errors.append(
                f"Selected candidate '{raw.selected_candidate_id}' is missing "
                "verification evidence."
            )
        else:
            selected_ev_id = selected_candidate.verification.evidence_id
            if selected_ev_id not in raw.cited_evidence_ids:
                errors.append(
                    "Cited evidenceIds must include the selected candidate's evidence "
                    f"'{selected_ev_id}'."
                )

    for claim in raw.cited_claims:
        validated = validate_claim_against_evidence(
            claim,
            candidates,
            evidence_store,
            expected_revision=expected_revision,
        )
        if validated.verified is not True:
            errors.append(
                f"Cited claim '{claim.claim_id}' failed verification: "
                f"{validated.rejection_reason or 'verification failed'}"
            )

    for alt in raw.rejected_alternatives:
        if alt.candidate_id not in candidates:
            errors.append(
                f"Rejected alternative references unknown candidate '{alt.candidate_id}'."
            )

    if not raw.rationale.strip():
        errors.append("Judge rationale must be non-empty.")
    if not raw.constraint_satisfaction_summary.strip():
        errors.append("Judge constraint_satisfaction_summary must be non-empty.")
    if not raw.debate_influence_summary.strip():
        errors.append("Judge debate_influence_summary must be non-empty.")
    if len(candidates) > 1 and not raw.key_trade_offs:
        errors.append(
            "Judge must report at least one key_trade_offs entry when multiple candidates exist."
        )

    return errors
