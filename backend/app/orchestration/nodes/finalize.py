"""Finalization node sealing terminal execution status, manual overrides, and timestamps."""

from __future__ import annotations

from typing import Any

from langgraph.runtime import Runtime

from app.orchestration.state import DebateGraphState, GraphRuntimeContext, parse_config
from app.schemas.common import utc_now
from app.schemas.judge import JudgeDecisionOutcome, JudgeVerdict
from app.schemas.orchestration import (
    DebateStatus,
    ExperimentMode,
    HumanInterventionRecord,
    HumanInterventionType,
    OrchestrationPhase,
    StopReason,
)


async def finalize_node(
    state: DebateGraphState,
    runtime: Runtime[GraphRuntimeContext],
) -> dict[str, Any]:
    """Finalize status, validate eligible-only manual overrides separately, and seal completion."""
    del runtime
    now = utc_now()
    config = parse_config(state)
    stop_reason_str = state.get("stop_reason")
    stop_reason = StopReason(stop_reason_str) if stop_reason_str else StopReason.CONSENSUS

    verdict_raw = state.get("verdict")
    verdict = JudgeVerdict.model_validate(verdict_raw) if verdict_raw else None

    updated_interventions: list[dict[str, Any]] = []
    if verdict is not None:
        eligible_ids = {r.candidate_id for r in verdict.ranked_candidates}
        for raw_int in state.get("interventions", []):
            rec = HumanInterventionRecord.model_validate(raw_int)
            if (
                rec.type == HumanInterventionType.SELECT_ELIGIBLE_CANDIDATE
                and rec.status == "deferred"
            ):
                if rec.target_candidate_id in eligible_ids:
                    verdict = verdict.model_copy(
                        update={
                            "manual_override": {
                                "interventionId": rec.intervention_id,
                                "userId": rec.user_id,
                                "selectedCandidateId": rec.target_candidate_id,
                                "reason": rec.reason,
                                "recordedAt": now.isoformat(),
                            }
                        }
                    )
                    rec = rec.model_copy(
                        update={
                            "status": "accepted",
                            "resolution_note": (
                                f"Manual selection of eligible candidate "
                                f"'{rec.target_candidate_id}' recorded separately from AI verdict."
                            ),
                            "resolved_at": now,
                        }
                    )
                else:
                    rec = rec.model_copy(
                        update={
                            "status": "rejected",
                            "resolution_note": (
                                f"Manual override rejected: candidate '{rec.target_candidate_id}' "
                                "is ineligible or does not exist."
                            ),
                            "resolved_at": now,
                        }
                    )
            updated_interventions.append(rec.model_dump(mode="json"))

    is_degraded = bool(state.get("is_degraded", False))
    degraded_reasons = list(state.get("degraded_reasons", []))

    if stop_reason == StopReason.CANCELLED:
        final_status = DebateStatus.CANCELLED
    elif stop_reason == StopReason.FATAL_ERROR:
        final_status = DebateStatus.FAILED
    elif stop_reason == StopReason.INSUFFICIENT_PROPOSALS:
        final_status = (
            DebateStatus.FAILED
            if len(state.get("initial_proposals", {})) == 0
            else DebateStatus.COMPLETED_DEGRADED
        )
    elif stop_reason == StopReason.REBUTTAL_FAILED:
        final_status = DebateStatus.COMPLETED_DEGRADED
        is_degraded = True
    elif (
        (
            verdict is None
            and stop_reason in (StopReason.BUDGET_EXHAUSTED, StopReason.DEADLINE_EXCEEDED)
        )
        or (verdict is not None and verdict.outcome == JudgeDecisionOutcome.EXECUTION_FAILURE)
    ):
        final_status = DebateStatus.FAILED
    elif is_degraded or (verdict is not None and verdict.degraded_ai_judgment):
        final_status = DebateStatus.COMPLETED_DEGRADED
        is_degraded = True
    elif config.experiment_mode != ExperimentMode.COMPETITIVE_DEBATE:
        final_status = DebateStatus.COMPLETED
        if stop_reason == StopReason.CONSENSUS:
            stop_reason = StopReason.BASELINE_COMPLETED
    else:
        final_status = DebateStatus.COMPLETED

    patch: dict[str, Any] = {
        "phase": OrchestrationPhase.FINALIZE.value,
        "status": final_status.value,
        "stop_reason": stop_reason.value,
        "is_degraded": is_degraded,
        "degraded_reasons": degraded_reasons,
        "completed_at": now.isoformat(),
    }
    if verdict is not None:
        patch["verdict"] = verdict.model_dump(mode="json")
    if updated_interventions:
        patch["interventions"] = updated_interventions
    return patch
