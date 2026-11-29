"""Idempotent, conflict-rejecting LangGraph state reducers."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

from app.schemas.orchestration import OrchestrationPhase

PHASE_SORT_ORDER: dict[str, int] = {
    OrchestrationPhase.INITIALIZE.value: 0,
    OrchestrationPhase.PROPOSAL.value: 1,
    OrchestrationPhase.BARRIER.value: 2,
    OrchestrationPhase.ARGUMENT.value: 3,
    OrchestrationPhase.CHALLENGE.value: 4,
    OrchestrationPhase.REBUTTAL.value: 5,
    OrchestrationPhase.REFINEMENT.value: 6,
    OrchestrationPhase.ROUND_DECISION.value: 7,
    OrchestrationPhase.EVALUATION.value: 8,
    OrchestrationPhase.JUDGE.value: 9,
    OrchestrationPhase.FINALIZE.value: 10,
}

_IMMUTABLE_CHALLENGE_FIELDS = (
    "challenge_id",
    "round_number",
    "challenger_agent_id",
    "target_agent_id",
    "target_candidate_id",
    "target_message_id",
    "evidence_ids",
    "explanation",
    "environment_revision",
)


class StateConflictError(ValueError):
    """Raised when an update attempts to mutate an immutable record with conflicting data."""


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, separators=(",", ":"))


def _records_equal(left: Any, right: Any) -> bool:
    return _canonical_json(left) == _canonical_json(right)


def merge_immutable_dict(
    existing: dict[str, dict[str, Any]] | None,
    incoming: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Merge keyed immutable records; identical retries are idempotent, conflicts raise."""
    merged = copy.deepcopy(existing or {})
    if not incoming:
        return merged
    for key, value in incoming.items():
        if key in merged:
            if not _records_equal(merged[key], value):
                raise StateConflictError(
                    f"Conflicting update rejected for immutable record ID '{key}'."
                )
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def merge_challenges(
    existing: dict[str, dict[str, Any]] | None,
    incoming: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Merge challenge records, protecting immutable fields while allowing resolution."""
    merged = copy.deepcopy(existing or {})
    if not incoming:
        return merged

    allowed_transitions: dict[str, set[str]] = {
        "open": {"open", "addressed", "resolved", "conceded", "rejected"},
        "addressed": {"addressed", "resolved", "conceded"},
        "resolved": {"resolved"},
        "conceded": {"conceded"},
        "rejected": {"rejected"},
    }

    for cid, record in incoming.items():
        if cid not in merged:
            merged[cid] = copy.deepcopy(record)
            continue

        current = merged[cid]
        if _records_equal(current, record):
            continue

        for field_name in _IMMUTABLE_CHALLENGE_FIELDS:
            if not _records_equal(current.get(field_name), record.get(field_name)):
                raise StateConflictError(
                    f"Conflicting immutable field '{field_name}' for challenge '{cid}'."
                )

        cur_status = str(current.get("status", "open"))
        new_status = str(record.get("status", "open"))
        if new_status not in allowed_transitions.get(cur_status, {cur_status}):
            raise StateConflictError(
                f"Illegal challenge status transition '{cur_status}' -> '{new_status}' for '{cid}'."
            )

        updated = copy.deepcopy(current)
        updated["status"] = new_status
        if record.get("response_message_id") is not None:
            existing_resp = updated.get("response_message_id")
            if existing_resp is not None and existing_resp != record.get("response_message_id"):
                raise StateConflictError(f"Conflicting response_message_id for challenge '{cid}'.")
            updated["response_message_id"] = record["response_message_id"]
        if record.get("resolution_note") is not None:
            updated["resolution_note"] = record["resolution_note"]
        merged[cid] = updated

    return merged


def _message_id_from_record(item: dict[str, Any]) -> str:
    if "message_id" in item:
        return str(item["message_id"])
    return str(item["argument"]["message_id"])


def _message_sort_key(item: dict[str, Any]) -> tuple[int, int, int, str, str]:
    arg = item.get("argument", item)
    return (
        int(arg.get("round_number", arg.get("round", 0))),
        PHASE_SORT_ORDER.get(str(arg.get("phase", "")), 99),
        int(item.get("sequence", 0)),
        str(arg.get("speaker_id", "")),
        str(arg.get("message_id", "")),
    )


def merge_append_messages(
    existing: list[dict[str, Any]] | None,
    incoming: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Append-only deduplicated message merge with deterministic presentation ordering."""
    by_id: dict[str, dict[str, Any]] = {}
    for item in existing or []:
        mid = _message_id_from_record(item)
        by_id[mid] = copy.deepcopy(item)

    for item in incoming or []:
        mid = _message_id_from_record(item)
        if mid in by_id:
            if not _records_equal(by_id[mid], item):
                raise StateConflictError(
                    f"Conflicting message payload rejected for message_id '{mid}'."
                )
        else:
            by_id[mid] = copy.deepcopy(item)

    return sorted(by_id.values(), key=_message_sort_key)


def make_unique_list_reducer(
    id_field: str,
) -> Callable[[list[dict[str, Any]] | None, list[dict[str, Any]] | None], list[dict[str, Any]]]:
    """Create an idempotent append-only list reducer keyed by `id_field`."""

    def _reducer(
        existing: list[dict[str, Any]] | None,
        incoming: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = copy.deepcopy(existing or [])
        index_by_id: dict[str, int] = {str(item[id_field]): idx for idx, item in enumerate(result)}
        for item in incoming or []:
            key = str(item[id_field])
            if key in index_by_id:
                existing_item = result[index_by_id[key]]
                if not _records_equal(existing_item, item):
                    raise StateConflictError(f"Conflicting record rejected for {id_field}='{key}'.")
            else:
                index_by_id[key] = len(result)
                result.append(copy.deepcopy(item))
        return result

    return _reducer


def merge_interventions(
    existing: list[dict[str, Any]] | None,
    incoming: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """
    Merge human intervention records keyed by intervention_id.

    Protects immutable request fields while allowing deferred -> accepted/rejected resolution.
    """
    result: list[dict[str, Any]] = copy.deepcopy(existing or [])
    index_by_id: dict[str, int] = {
        str(item["intervention_id"]): idx for idx, item in enumerate(result)
    }
    immutable_fields = ("intervention_id", "user_id", "type", "target_candidate_id", "reason")
    allowed = {
        "deferred": {"deferred", "accepted", "rejected"},
        "accepted": {"accepted"},
        "rejected": {"rejected"},
    }

    for item in incoming or []:
        iid = str(item["intervention_id"])
        if iid not in index_by_id:
            index_by_id[iid] = len(result)
            result.append(copy.deepcopy(item))
            continue

        current = result[index_by_id[iid]]
        if _records_equal(current, item):
            continue

        for field_name in immutable_fields:
            if not _records_equal(current.get(field_name), item.get(field_name)):
                raise StateConflictError(
                    f"Conflicting immutable field '{field_name}' for intervention '{iid}'."
                )

        cur_status = str(current.get("status", "deferred"))
        new_status = str(item.get("status", "deferred"))
        if new_status not in allowed.get(cur_status, {cur_status}):
            raise StateConflictError(
                f"Illegal intervention status '{cur_status}' -> '{new_status}' for '{iid}'."
            )
        result[index_by_id[iid]] = copy.deepcopy(item)

    return result


def merge_rounds(
    existing: list[dict[str, Any]] | None,
    incoming: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Merge DebateRound summaries keyed by round_number, allowing round completion updates."""
    by_round: dict[int, dict[str, Any]] = {}
    for item in existing or []:
        r = int(item.get("round_number", item.get("round", 0)))
        by_round[r] = copy.deepcopy(item)
    for item in incoming or []:
        r = int(item.get("round_number", item.get("round", 0)))
        by_round[r] = copy.deepcopy(item)
    return [by_round[k] for k in sorted(by_round)]


def merge_string_set(
    existing: list[str] | None,
    incoming: list[str] | None,
) -> list[str]:
    """Append unique strings in stable insertion order."""
    seen: set[str] = set()
    merged: list[str] = []
    for item in (existing or []) + (incoming or []):
        if item not in seen:
            seen.add(item)
            merged.append(item)
    return merged


def merge_staged_results(
    existing: dict[str, dict[str, Any]] | None,
    incoming: dict[str, dict[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Accumulate parallel results by operation_id; barrier clears via {'__clear__': True}."""
    if incoming is not None and incoming.get("__clear__") is True:
        return {}
    return merge_immutable_dict(existing, incoming)
