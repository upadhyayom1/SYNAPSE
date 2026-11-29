"""Adaptive round policy, termination checks, and human intervention handling."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from app.evaluation.ranking import evaluate_candidates
from app.orchestration.budgets import has_budget_for_round
from app.orchestration.events import EventEmitter
from app.orchestration.state import DebateGraphState, parse_config, parse_ledger
from app.schemas.common import new_id, stable_digest, utc_now
from app.schemas.debate import RequestedAction
from app.schemas.events import DebateEventType
from app.schemas.evidence import EvidenceRecord
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import (
    ChallengeRecord,
    HumanInterventionRecord,
    HumanInterventionRequest,
    HumanInterventionType,
    StopReason,
)


def decide_round_continuation(
    state: DebateGraphState,
    *,
    now: datetime,
) -> tuple[bool, StopReason | None, str]:
    """
    Deterministically decide whether another debate round is justified and permitted.

    Agent round requests are strictly advisory; hard bounds, budgets, deadlines, and
    convergence take precedence.
    """
    config = parse_config(state)
    ledger = parse_ledger(state)
    budgets = config.budgets
    current_round = state["round"]

    if state["status"] in ("cancelled", "cancelling"):
        return False, StopReason.CANCELLED, "Execution cancelled."

    if (
        current_round == 1
        and budgets.require_rebuttal_round
        and not state.get("rebuttal_satisfied", False)
    ):
        return (
            False,
            StopReason.REBUTTAL_FAILED,
            "Mandatory Round 1 substantive rebuttal could not be completed.",
        )

    if current_round >= budgets.max_rounds:
        return (
            False,
            StopReason.MAX_ROUNDS_REACHED,
            f"Reached configured maximum debate rounds ({budgets.max_rounds}).",
        )

    if now >= datetime.fromisoformat(state["deadline_at"]):
        return False, StopReason.DEADLINE_EXCEEDED, "Execution deadline reached."

    budget_ok, budget_msg = has_budget_for_round(
        ledger,
        budgets,
        num_agents=len(config.agents),
        deadline_at=datetime.fromisoformat(state["deadline_at"]),
        now=now,
    )
    if not budget_ok:
        return False, StopReason.BUDGET_EXHAUSTED, budget_msg

    # Inspect unresolved challenges and candidate score progress
    challenges = [ChallengeRecord.model_validate(c) for c in state.get("challenges", {}).values()]
    open_challenges = [c for c in challenges if c.status == "open"]

    round_requests = [
        r
        for r in state.get("round_requests", [])
        if int(r.get("round_number", r.get("round", 0))) == current_round
    ]
    human_extra_round = any(
        i.get("type") == HumanInterventionType.REQUEST_ROUND.value
        and i.get("status") == "accepted"
        and int(i.get("round_number", i.get("round", 0))) == current_round
        for i in state.get("interventions", [])
    )

    if human_extra_round:
        return (
            True,
            None,
            "Authorized human intervention requested an additional debate round within budget.",
        )

    refined_this_round = [
        c
        for c in state.get("candidates", {}).values()
        if c.get("parent_candidate_id") is not None
        and any(
            int(rr.get("round_number", rr.get("round", 0))) == current_round
            and rr.get("agent_id") == c.get("agent_id")
            for rr in state.get("refinement_requests", [])
        )
    ]

    # Compute current best deterministic score across eligible candidates for convergence check
    candidates = {
        k: PathResultAdapter.model_validate(v) for k, v in state.get("candidates", {}).items()
    }
    evidence_store = {
        k: EvidenceRecord.model_validate(v) for k, v in state.get("evidence", {}).items()
    }
    eval_summary = evaluate_candidates(
        candidates,
        evidence_store,
        config.judge,
        expected_revision=config.environment_summary.environment_revision,
    )
    current_best = (
        eval_summary.ranked_candidates[0].total_score if eval_summary.ranked_candidates else None
    )
    prev_best = state.get("last_best_score")

    if not open_challenges and not refined_this_round and not round_requests:
        return (
            False,
            StopReason.CONSENSUS,
            "No unresolved challenges or refinement proposals remain; agents reached consensus.",
        )

    if not open_challenges and refined_this_round:
        # Newly refined candidates justify peer evaluation unless round>=2 saw no score delta.
        if (
            current_round >= 2
            and current_best is not None
            and prev_best is not None
            and abs(current_best - prev_best) < budgets.min_improvement_score_delta
            and not round_requests
        ):
            return (
                False,
                StopReason.NO_MATERIAL_IMPROVEMENT,
                "Refinements produced no material score improvement and no open issues remain.",
            )
        return (
            True,
            None,
            "New evidence-backed candidate refinement(s) require peer evaluation in next round.",
        )

    if open_challenges:
        return (
            True,
            None,
            f"{len(open_challenges)} unresolved challenge(s) justify an adaptive round.",
        )

    if round_requests:
        # Honor advisory round requests only when tied to an unresolved issue or candidate.
        valid_req = any(
            (
                req.get("issue_id")
                and req["issue_id"] in state.get("challenges", {})
                and state["challenges"][req["issue_id"]].get("status") != "resolved"
            )
            or any(
                ch.status != "resolved"
                and (
                    ch.target_candidate_id == req.get("target_candidate_id")
                    or ch.target_agent_id == req.get("agent_id")
                )
                for ch in challenges
            )
            for req in round_requests
        )
        if valid_req:
            return (
                True,
                None,
                "Unresolved issue referenced by advisory round request justifies continuing.",
            )

    if (
        current_round >= 2
        and current_best is not None
        and prev_best is not None
        and abs(current_best - prev_best) < budgets.min_improvement_score_delta
    ):
        return (
            False,
            StopReason.NO_MATERIAL_IMPROVEMENT,
            "No material candidate improvement observed and no open challenges remain.",
        )

    return (
        False,
        StopReason.CONSENSUS,
        "Sufficient convergence achieved across competing proposals.",
    )


async def apply_human_interventions(
    interventions: list[HumanInterventionRequest],
    state: DebateGraphState,
    emitter: EventEmitter,
) -> dict[str, Any]:
    """
    Validate and apply queued P2 human interventions at a safe graph boundary.

    Human interventions never bypass hard mission constraints, budgets, or candidate eligibility.
    """
    if not interventions:
        return {}

    config = parse_config(state)
    known_agents = {a.agent_id for a in config.agents}
    candidates = state.get("candidates", {})
    evidence = state.get("evidence", {})
    messages: dict[str, dict[str, Any]] = {}
    for rec in state.get("messages", []):
        arg = rec.get("argument", rec)
        mid = arg.get("message_id")
        if mid:
            messages[str(mid)] = rec
    current_round = max(1, state["round"])

    new_records: list[dict[str, Any]] = []
    new_challenges: dict[str, dict[str, Any]] = {}

    for req in interventions:
        await emitter.emit(
            event_type=DebateEventType.INTERVENTION_RECEIVED.value,
            round_num=state["round"],
            phase=state["phase"],
            logical_key=f"int_recv_{req.intervention_id}",
            payload={
                "interventionId": req.intervention_id,
                "type": req.type.value,
                "userId": req.user_id,
                "targetAgentId": req.target_agent_id,
                "targetCandidateId": req.target_candidate_id,
            },
        )

        status = "accepted"
        note = "Intervention validated and applied."

        if req.type in (
            HumanInterventionType.CHALLENGE,
            HumanInterventionType.REQUEST_EVIDENCE,
            HumanInterventionType.REQUEST_CLARIFICATION,
        ):
            target_agent = req.target_agent_id
            if target_agent is None and req.target_candidate_id in candidates:
                target_agent = candidates[req.target_candidate_id]["agent_id"]

            if target_agent is None or target_agent not in known_agents:
                status = "rejected"
                note = "Missing or unknown target_agent_id."
            elif req.target_candidate_id and req.target_candidate_id not in candidates:
                status = "rejected"
                note = f"Unknown target_candidate_id '{req.target_candidate_id}'."
            elif req.target_message_id and req.target_message_id not in messages:
                status = "rejected"
                note = f"Unknown target_message_id '{req.target_message_id}'."
            elif any(ev_id not in evidence for ev_id in req.evidence_ids):
                status = "rejected"
                note = "Intervention cited unknown evidence ID."
            else:
                ch_id = new_id("ch_human")
                sig = stable_digest(
                    "human",
                    req.user_id,
                    target_agent,
                    req.target_candidate_id or "",
                    req.reason[:80],
                    length=16,
                )
                ch = ChallengeRecord(
                    challenge_id=ch_id,
                    round_number=current_round,
                    challenger_agent_id=f"human:{req.user_id}",
                    challenger_name=f"Human ({req.user_id})",
                    target_agent_id=target_agent,
                    target_candidate_id=req.target_candidate_id,
                    target_message_id=req.target_message_id,
                    evidence_ids=req.evidence_ids,
                    claims=[],
                    explanation=req.reason,
                    requested_action=RequestedAction.REQUEST_REBUTTAL,
                    issue_signature=sig,
                    status="open",
                    environment_revision=config.environment_summary.environment_revision,
                )
                new_challenges[ch_id] = ch.model_dump(mode="json")
                note = f"Recorded human challenge '{ch_id}' for target '{target_agent}'."

        elif req.type == HumanInterventionType.REQUEST_ROUND:
            if state["round"] >= config.budgets.max_rounds:
                status = "rejected"
                note = f"Cannot exceed max_rounds ({config.budgets.max_rounds})."
            else:
                note = "Human extra-round request queued for round decision."

        elif req.type == HumanInterventionType.SELECT_ELIGIBLE_CANDIDATE:
            if not req.target_candidate_id:
                status = "rejected"
                note = "Manual selection requires a non-empty target_candidate_id."
            else:
                status = "deferred"
                note = "Manual selection deferred to post-eligibility validation in finalization."

        rec = HumanInterventionRecord(
            intervention_id=req.intervention_id,
            user_id=req.user_id,
            type=req.type,
            target_agent_id=req.target_agent_id,
            target_candidate_id=req.target_candidate_id,
            target_message_id=req.target_message_id,
            evidence_ids=req.evidence_ids,
            reason=req.reason,
            status=status,  # type: ignore[arg-type]
            resolution_note=note,
            round_number=state["round"],
            resolved_at=utc_now(),
        )
        new_records.append(rec.model_dump(mode="json"))

        await emitter.emit(
            event_type=DebateEventType.INTERVENTION_RESOLVED.value,
            round_num=state["round"],
            phase=state["phase"],
            logical_key=f"int_res_{req.intervention_id}",
            payload={
                "interventionId": req.intervention_id,
                "status": status,
                "resolutionNote": note,
            },
        )

    patch: dict[str, Any] = {"interventions": new_records}
    if new_challenges:
        patch["challenges"] = new_challenges
    return patch
