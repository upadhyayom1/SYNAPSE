"""Deterministic budget reservation, enforcement, and per-operation reconciliation."""

from __future__ import annotations

from datetime import datetime

from app.schemas.agent import DebatePhase, PhaseBudgetAllocation, ResourceUsage
from app.schemas.common import stable_digest
from app.schemas.debate import BudgetLedger, ExecutionBudgets, OperationReservation


def make_operation_id(
    session_id: str,
    attempt: int,
    phase: DebatePhase,
    round_num: int,
    agent_id: str,
    qualifier: str = "",
) -> str:
    """Create a deterministic stable operation ID for retry-safe execution."""
    suffix = stable_digest(
        session_id, attempt, phase.value, round_num, agent_id, qualifier, length=10
    )
    return f"op_{phase.value}_r{round_num}_{agent_id}_{suffix}"


def _sum_optional_tokens(current: int | None, added: int | None) -> int | None:
    if current is None:
        return added
    if added is None:
        return current
    return current + added


def total_committed_model_calls(ledger: BudgetLedger) -> int:
    """Return consumed + currently reserved model calls."""
    return ledger.consumed_model_calls + ledger.reserved_model_calls


def total_committed_tool_calls(ledger: BudgetLedger) -> int:
    """Return consumed + currently reserved tool calls."""
    return ledger.consumed_tool_calls + ledger.reserved_tool_calls


def total_committed_refinements(ledger: BudgetLedger) -> int:
    """Return consumed + currently reserved refinement attempts."""
    return ledger.consumed_refinements + ledger.reserved_refinements


def available_model_calls(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    *,
    reserve_judge_calls: bool = True,
) -> int:
    """Return remaining global model calls, optionally protecting judge budget."""
    judge_reserve = (
        max(0, budgets.max_judge_calls - ledger.consumed_judge_calls) if reserve_judge_calls else 0
    )
    remaining = budgets.max_total_model_calls - total_committed_model_calls(ledger) - judge_reserve
    return max(0, remaining)


def available_tool_calls(ledger: BudgetLedger, budgets: ExecutionBudgets) -> int:
    """Return remaining global tool calls."""
    return max(0, budgets.max_total_tool_calls - total_committed_tool_calls(ledger))


def agent_remaining_model_calls(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    agent_id: str,
) -> int:
    """Return remaining model calls permitted for `agent_id`."""
    used = ledger.agent_model_calls.get(agent_id, 0)
    reserved = sum(
        res.model_calls for res in ledger.active_reservations.values() if res.agent_id == agent_id
    )
    return max(0, budgets.max_agent_model_calls - used - reserved)


def agent_remaining_tool_calls(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    agent_id: str,
) -> int:
    """Return remaining tool calls permitted for `agent_id`."""
    used = ledger.agent_tool_calls.get(agent_id, 0)
    reserved = sum(
        res.tool_calls for res in ledger.active_reservations.values() if res.agent_id == agent_id
    )
    return max(0, budgets.max_agent_tool_calls - used - reserved)


def agent_remaining_refinements(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    agent_id: str,
) -> int:
    """Return remaining refinement attempts permitted for `agent_id`."""
    used = ledger.agent_refinements.get(agent_id, 0)
    reserved = sum(
        res.refinements for res in ledger.active_reservations.values() if res.agent_id == agent_id
    )
    return max(0, budgets.max_agent_refinements - used - reserved)


def check_token_budget_ok(ledger: BudgetLedger, budgets: ExecutionBudgets) -> bool:
    """Return True if token ceiling has not been exceeded (or is unset/unavailable)."""
    if budgets.max_total_tokens is None:
        return True
    if not ledger.tokens_available or ledger.consumed_total_tokens is None:
        return True
    return ledger.consumed_total_tokens < budgets.max_total_tokens


def reserve_phase_allocations(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    requests: list[tuple[str, str, int, int, int]],
    *,
    timeout_s: float,
    reserve_judge_calls: bool = True,
) -> tuple[BudgetLedger, dict[str, PhaseBudgetAllocation], list[str]]:
    """
    Atomically reserve budgets for a parallel phase before fan-out.

    `requests` holds `(operation_id, agent_id, model_calls, tool_calls, refinements)`.
    Returns `(updated_ledger, allocations_by_op_id, rejected_reasons)`.
    """
    updated = ledger.model_copy(deep=True)
    allocations: dict[str, PhaseBudgetAllocation] = {}
    rejected: list[str] = []

    if not check_token_budget_ok(updated, budgets):
        return updated, allocations, ["Token budget exhausted."]

    for op_id, agent_id, want_model, want_tool, want_refine in requests:
        if op_id in updated.reconciled_operations:
            continue
        if op_id in updated.active_reservations:
            res = updated.active_reservations[op_id]
            allocations[op_id] = PhaseBudgetAllocation(
                max_model_calls=res.model_calls,
                max_tool_calls=res.tool_calls,
                max_tokens=(
                    max(1, budgets.max_total_tokens - (updated.consumed_total_tokens or 0))
                    if budgets.max_total_tokens is not None
                    else None
                ),
                timeout_s=timeout_s,
            )
            continue

        glob_model = available_model_calls(
            updated, budgets, reserve_judge_calls=reserve_judge_calls
        )
        ag_model = agent_remaining_model_calls(updated, budgets, agent_id)
        grant_model = min(want_model, glob_model, ag_model)

        if grant_model < 1:
            rejected.append(
                f"Insufficient model-call budget for agent '{agent_id}' "
                f"(global={glob_model}, agent={ag_model})."
            )
            continue

        glob_tool = available_tool_calls(updated, budgets)
        ag_tool = agent_remaining_tool_calls(updated, budgets, agent_id)
        grant_tool = min(want_tool, glob_tool, ag_tool)

        grant_refine = 0
        if want_refine > 0:
            glob_refine = max(
                0,
                budgets.max_refinement_attempts - total_committed_refinements(updated),
            )
            ag_refine = agent_remaining_refinements(updated, budgets, agent_id)
            grant_refine = min(want_refine, glob_refine, ag_refine)
            if grant_refine < 1:
                rejected.append(f"Refinement budget exhausted for agent '{agent_id}'.")
                continue

        updated.reserved_model_calls += grant_model
        updated.reserved_tool_calls += grant_tool
        updated.reserved_refinements += grant_refine
        updated.active_reservations[op_id] = OperationReservation(
            agent_id=agent_id,
            model_calls=grant_model,
            tool_calls=grant_tool,
            refinements=grant_refine,
        )
        allocations[op_id] = PhaseBudgetAllocation(
            max_model_calls=grant_model,
            max_tool_calls=grant_tool,
            max_tokens=(
                max(1, budgets.max_total_tokens - (updated.consumed_total_tokens or 0))
                if budgets.max_total_tokens is not None
                else None
            ),
            timeout_s=timeout_s,
        )

    return updated, allocations, rejected


def reconcile_operation_usage(
    ledger: BudgetLedger,
    *,
    operation_id: str,
    agent_id: str,
    usage: ResourceUsage,
    is_refinement: bool = False,
    is_judge: bool = False,
) -> BudgetLedger:
    """Reconcile actual usage exactly once per stable operation_id."""
    if operation_id in ledger.reconciled_operations:
        return ledger

    updated = ledger.model_copy(deep=True)
    res = updated.active_reservations.pop(operation_id, None)
    if res is not None:
        updated.reserved_model_calls = max(0, updated.reserved_model_calls - res.model_calls)
        updated.reserved_tool_calls = max(0, updated.reserved_tool_calls - res.tool_calls)
        updated.reserved_refinements = max(0, updated.reserved_refinements - res.refinements)

    updated.consumed_model_calls += usage.model_calls
    updated.failed_model_calls += usage.failed_model_calls
    updated.consumed_tool_calls += usage.tool_calls
    updated.failed_tool_calls += usage.failed_tool_calls

    if is_judge:
        updated.consumed_judge_calls += usage.model_calls
    else:
        updated.agent_model_calls[agent_id] = (
            updated.agent_model_calls.get(agent_id, 0) + usage.model_calls
        )
        updated.agent_tool_calls[agent_id] = (
            updated.agent_tool_calls.get(agent_id, 0) + usage.tool_calls
        )

    if is_refinement:
        updated.consumed_refinements += 1
        updated.agent_refinements[agent_id] = updated.agent_refinements.get(agent_id, 0) + 1

    if usage.tokens_available and (
        usage.total_tokens is not None
        or usage.input_tokens is not None
        or usage.output_tokens is not None
    ):
        updated.tokens_available = True
        updated.consumed_input_tokens = _sum_optional_tokens(
            updated.consumed_input_tokens, usage.input_tokens
        )
        updated.consumed_output_tokens = _sum_optional_tokens(
            updated.consumed_output_tokens, usage.output_tokens
        )
        computed_total = usage.total_tokens
        if (
            computed_total is None
            and usage.input_tokens is not None
            and usage.output_tokens is not None
        ):
            computed_total = usage.input_tokens + usage.output_tokens
        updated.consumed_total_tokens = _sum_optional_tokens(
            updated.consumed_total_tokens, computed_total
        )

    updated.reconciled_operations.append(operation_id)
    return updated


def has_budget_for_round(
    ledger: BudgetLedger,
    budgets: ExecutionBudgets,
    *,
    num_agents: int,
    deadline_at: datetime,
    now: datetime,
) -> tuple[bool, str]:
    """Check whether sufficient global model/tool/token/time budget remains for another round."""
    if now >= deadline_at:
        return False, "Execution deadline reached."
    if not check_token_budget_ok(ledger, budgets):
        return False, "Token budget exhausted."

    # A substantive next round needs at least 2 agents for arguments/challenges/rebuttals.
    min_calls_for_round = max(2, num_agents)
    rem_model = available_model_calls(ledger, budgets, reserve_judge_calls=True)
    if rem_model < min_calls_for_round:
        return (
            False,
            f"Remaining non-judge model calls ({rem_model}) insufficient for another round "
            f"(minimum required {min_calls_for_round}, judge reserve protected).",
        )
    return True, "Sufficient budget remains."
