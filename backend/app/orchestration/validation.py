"""Canonical validation for configs, provenance, claims, challenges, and rebuttals."""

from __future__ import annotations

from app.evaluation.claims import validate_claim_against_evidence
from app.schemas.agent import (
    AgentProposal,
    Argument,
    ArgumentType,
    ChallengeRecord,
    DebatePhase,
    RequestedAction,
)
from app.schemas.common import stable_digest
from app.schemas.debate import DebateConfig, ExperimentMode
from app.schemas.evidence import Claim, ClaimStatus, EvidenceRecord
from app.schemas.navigation import PathOutcome, PathResult, VerificationResult


def validate_debate_config_runtime(config: DebateConfig) -> tuple[list[str], list[str]]:
    """
    Validate runtime debate configuration invariants.

    Returns `(errors, warnings)`. Any non-empty `errors` blocks execution prior to LLM calls.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if config.mission.environment_revision != config.environment.revision:
        errors.append(
            f"Mission revision ({config.mission.environment_revision}) != "
            f"environment revision ({config.environment.revision})."
        )

    agent_ids = [a.agent_id for a in config.agents]
    if len(set(agent_ids)) != len(agent_ids):
        errors.append("Duplicate agent_id values detected in DebateConfig.")

    if config.experiment_mode == ExperimentMode.COMPETITIVE_DEBATE and not (
        config.budgets.min_agents <= len(config.agents) <= config.budgets.max_agents
    ):
        errors.append(
            f"Configured agent count {len(config.agents)} outside allowed range "
            f"[{config.budgets.min_agents}, {config.budgets.max_agents}]."
        )

    objectives = [a.objective for a in config.agents]
    if len(config.agents) > 1 and len(set(objectives)) == 1:
        warnings.append(
            f"All {len(config.agents)} agents share the same objective '{objectives[0].value}'; "
            "lack of objective diversity may limit debate trade-off exploration."
        )

    if config.budgets.max_total_model_calls < len(config.agents) + config.budgets.max_judge_calls:
        errors.append(
            "max_total_model_calls is too small for one proposal per agent plus judge reserve."
        )

    return errors, warnings


def is_substantive_proposal(
    proposal: AgentProposal | None,
    candidate: PathResult | None,
    verification: VerificationResult | None,
    *,
    expected_revision: int,
) -> tuple[bool, str]:
    """
    Check whether a proposal is substantive under Member 2 policy.

    A substantive proposal has either a verified route candidate (`found` + valid verification
    at current revision) OR a documented tool-proven inability (`infeasible` with proof/evidence)
    backed by actual navigation evidence from Member 3.
    """
    if proposal is None:
        return False, "Missing proposal payload."
    if proposal.environment_revision != expected_revision:
        return False, "Proposal environment_revision mismatch."
    if candidate is None or verification is None:
        if proposal.infeasible_proven and proposal.evidence_ids:
            return True, "Tool-proven infeasibility documented."
        return False, "Proposal lacks an authoritative navigation PathResult/VerificationResult."
    if candidate.environment_revision != expected_revision:
        return False, "Candidate environment_revision mismatch."
    if verification.environment_revision != expected_revision:
        return False, "Verification environment_revision mismatch."
    if (
        candidate.outcome == PathOutcome.FOUND
        and candidate.verification.evidence_id == verification.evidence_id
    ):
        return True, "Substantive navigation candidate with authoritative verification."
    if candidate.outcome == PathOutcome.INFEASIBLE and candidate.planner_proof_infeasible:
        return True, "Tool-proven infeasible navigation outcome."
    return False, f"Candidate outcome '{candidate.outcome.value}' is not substantive."


def compute_identical_path_groups(candidates: dict[str, PathResult]) -> list[list[str]]:
    """Group candidate IDs that share an identical path_hash (for honest reporting)."""
    by_hash: dict[str, list[str]] = {}
    for cid in sorted(candidates):
        cand = candidates[cid]
        if cand.outcome == PathOutcome.FOUND and cand.path:
            by_hash.setdefault(cand.path_hash, []).append(cid)
    return [group for group in by_hash.values() if len(group) > 1]


def validate_argument_message(
    msg: Argument,
    *,
    expected_phase: DebatePhase,
    expected_round: int,
    expected_speaker_id: str,
    expected_revision: int,
    known_agent_ids: set[str],
    candidates: dict[str, PathResult],
    evidence_store: dict[str, EvidenceRecord],
    challenges: dict[str, ChallengeRecord] | None = None,
) -> Argument:
    """Validate provenance, references, and claims on a public Argument record."""
    issues: list[str] = []

    if msg.speaker_id != expected_speaker_id or msg.speaker_id not in known_agent_ids:
        issues.append(f"Invalid speaker_id '{msg.speaker_id}' (expected '{expected_speaker_id}').")
    if msg.phase != expected_phase:
        issues.append(f"Phase mismatch '{msg.phase.value}' != '{expected_phase.value}'.")
    if msg.round != expected_round:
        issues.append(f"Round mismatch {msg.round} != {expected_round}.")
    if msg.environment_revision != expected_revision:
        issues.append(f"Revision mismatch {msg.environment_revision} != {expected_revision}.")

    is_human_challenge_reply = (
        msg.target_agent_id is not None
        and msg.target_agent_id.startswith("human:")
        and msg.response_to is not None
        and challenges is not None
        and msg.response_to in challenges
        and challenges[msg.response_to].challenger_agent_id == msg.target_agent_id
    )
    if (
        msg.target_agent_id is not None
        and msg.target_agent_id not in known_agent_ids
        and not is_human_challenge_reply
    ):
        issues.append(f"Unknown target_agent_id '{msg.target_agent_id}'.")

    if msg.target_candidate_id is not None:
        cand = candidates.get(msg.target_candidate_id)
        if cand is None or cand.environment_revision != expected_revision:
            issues.append(f"Unknown or stale target_candidate_id '{msg.target_candidate_id}'.")

    if (
        msg.response_to is not None
        and challenges is not None
        and msg.type
        in (
            ArgumentType.REBUTTAL,
            ArgumentType.COUNTERARGUMENT,
            ArgumentType.CONCESSION,
            ArgumentType.CLARIFICATION,
        )
    ) and msg.response_to not in challenges:
        issues.append(f"response_to references unknown challenge_id '{msg.response_to}'.")

    valid_ev_ids: list[str] = []
    for ev_id in msg.evidence_ids:
        ev = evidence_store.get(ev_id)
        if ev is None or ev.environment_revision != expected_revision:
            issues.append(f"Unknown or stale evidence_id '{ev_id}'.")
        else:
            valid_ev_ids.append(ev_id)

    validated_claims: list[Claim] = []
    rejected_claims = 0
    for claim in msg.claims:
        checked = validate_claim_against_evidence(
            claim,
            candidates,
            evidence_store,
            expected_revision=expected_revision,
        )
        if checked.status != ClaimStatus.VALIDATED:
            rejected_claims += 1
        validated_claims.append(checked)

    if issues:
        return msg.model_copy(
            update={
                "claims": validated_claims,
                "status": "rejected",
                "rejection_reason": "; ".join(issues),
            }
        )

    if validated_claims and rejected_claims == len(validated_claims):
        return msg.model_copy(
            update={
                "claims": validated_claims,
                "status": "quarantined",
                "rejection_reason": "All structured claims failed canonical evidence validation.",
            }
        )

    return msg.model_copy(
        update={
            "claims": validated_claims,
            "evidence_ids": valid_ev_ids,
            "status": "accepted",
            "rejection_reason": (
                f"{rejected_claims} unsupported claim(s) quarantined."
                if rejected_claims > 0
                else None
            ),
        }
    )


def compute_issue_signature(challenge: ChallengeRecord) -> str:
    """Compute a deterministic signature to prevent duplicate endless challenges."""
    claim_keys = sorted(
        f"{c.metric_key}:{c.relation.value}:{c.candidate_id}" for c in challenge.claims
    )
    return stable_digest(
        challenge.challenger_agent_id,
        challenge.target_agent_id,
        challenge.target_candidate_id or "",
        challenge.requested_action.value,
        claim_keys or challenge.explanation.strip().lower()[:120],
        length=16,
    )


def validate_challenge_record(
    challenge: ChallengeRecord,
    *,
    expected_round: int,
    expected_challenger_id: str,
    expected_revision: int,
    known_agent_ids: set[str],
    candidates: dict[str, PathResult],
    evidence_store: dict[str, EvidenceRecord],
    existing_messages: dict[str, Argument],
    existing_challenges: dict[str, ChallengeRecord],
) -> tuple[ChallengeRecord, bool, str | None]:
    """
    Validate a challenge's target, evidence, claims, and duplicate signature.

    Returns `(normalized_challenge, is_accepted, rejection_reason)`.
    """
    errors: list[str] = []

    if challenge.challenger_agent_id != expected_challenger_id:
        errors.append(
            f"Challenger '{challenge.challenger_agent_id}' mismatches '{expected_challenger_id}'."
        )
    if challenge.target_agent_id not in known_agent_ids:
        errors.append(f"Target agent '{challenge.target_agent_id}' does not exist.")
    if challenge.target_agent_id == challenge.challenger_agent_id:
        errors.append("An agent cannot challenge itself.")
    if challenge.round != expected_round:
        errors.append(f"Challenge round {challenge.round} != {expected_round}.")
    if challenge.environment_revision != expected_revision:
        errors.append(
            f"Challenge revision {challenge.environment_revision} != {expected_revision}."
        )

    if challenge.target_candidate_id is not None:
        cand = candidates.get(challenge.target_candidate_id)
        if cand is None or cand.environment_revision != expected_revision:
            errors.append(
                f"Target candidate '{challenge.target_candidate_id}' is missing or stale."
            )
        elif cand.agent_id != challenge.target_agent_id:
            errors.append(
                f"Target candidate '{challenge.target_candidate_id}' belongs to '{cand.agent_id}', "
                f"not '{challenge.target_agent_id}'."
            )

    if (
        challenge.target_message_id is not None
        and challenge.target_message_id not in existing_messages
    ):
        errors.append(f"Target message '{challenge.target_message_id}' does not exist.")

    for ev_id in challenge.evidence_ids:
        ev = evidence_store.get(ev_id)
        if ev is None or ev.environment_revision != expected_revision:
            errors.append(f"Challenge references missing or stale evidence '{ev_id}'.")

    validated_claims: list[Claim] = []
    for claim in challenge.claims:
        checked = validate_claim_against_evidence(
            claim,
            candidates,
            evidence_store,
            expected_revision=expected_revision,
        )
        validated_claims.append(checked)

    if validated_claims and all(c.status != ClaimStatus.VALIDATED for c in validated_claims):
        errors.append("All challenge claims failed canonical evidence verification.")

    sig = challenge.issue_signature or compute_issue_signature(challenge)
    if not errors:
        for prev in existing_challenges.values():
            if prev.challenge_id != challenge.challenge_id and prev.issue_signature == sig:
                errors.append(
                    f"Duplicate challenge signature '{sig}' already recorded in round {prev.round}."
                )
                break

    if errors:
        reason = "; ".join(errors)
        return (
            challenge.model_copy(
                update={
                    "claims": validated_claims,
                    "issue_signature": sig,
                    "status": "rejected",
                    "resolution_note": reason,
                }
            ),
            False,
            reason,
        )

    return (
        challenge.model_copy(
            update={
                "claims": validated_claims,
                "issue_signature": sig,
                "status": "open",
            }
        ),
        True,
        None,
    )


def is_substantive_rebuttal_message(
    msg: Argument,
    *,
    incoming_challenges: dict[str, ChallengeRecord],
    comparative_critique_mode: bool,
) -> bool:
    """
    Determine whether an Argument satisfies the substantive rebuttal requirement.

    Generic statements lacking target linkage and verified evidence do NOT qualify.
    """
    if msg.status == "rejected":
        return False
    if not msg.summary.strip():
        return False

    has_valid_claim = any(c.status == ClaimStatus.VALIDATED for c in msg.claims)
    has_evidence = len(msg.evidence_ids) > 0

    if incoming_challenges:
        if msg.response_to is None or msg.response_to not in incoming_challenges:
            return False
        target_ch = incoming_challenges[msg.response_to]
        if msg.speaker_id != target_ch.target_agent_id:
            return False
        if msg.type == ArgumentType.CONCESSION or msg.requested_action in (
            RequestedAction.CONCEDE,
            RequestedAction.REFINE,
        ):
            return bool(msg.summary.strip())
        return has_valid_claim or has_evidence

    if comparative_critique_mode:
        targets_other = (
            msg.target_agent_id is not None and msg.target_agent_id != msg.speaker_id
        ) or (msg.target_candidate_id is not None)
        return targets_other and (has_valid_claim or has_evidence)

    return False
