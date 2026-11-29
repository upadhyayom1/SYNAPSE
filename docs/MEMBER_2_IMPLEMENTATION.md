# Member 2 Implementation — LangGraph Debate & Decision Engine

> Authoritative implementation guide and requirement traceability record for Member 2's RoboDebate orchestration, evaluation, judging, and benchmarking subsystem. Does not replace root [AGENTS.md](../AGENTS.md) or [MEMBER_1_AGENT_AND_TOOL_ENGINE.md](../personal/MEMBER_1_AGENT_AND_TOOL_ENGINE.md) / [MEMBER_2_DEBATE_AND_JUDGE_ENGINE.md](../personal/MEMBER_2_DEBATE_AND_JUDGE_ENGINE.md).

## 1. Architecture Summary

The Member 2 engine implements a pure-Python, transport-independent, checkpoint-capable multi-agent navigation decision workflow using **LangGraph (`StateGraph`)** and **Pydantic v2** contracts. It runs standalone without FastAPI, MongoDB, Redis, or a frontend, while exposing typed injection ports (`AgentRuntime`, `JudgeModelPort`, `EventSink`, `ControlPort`, `NavigationPort`, and LangGraph `BaseCheckpointSaver`) for Member 1, Member 3, and platform integration.

### Implemented Module Responsibilities

| Module | Purpose |
|---|---|
| `backend/app/schemas/common.py` | `CamelModel` base config (`snake_case` Python / `camelCase` JSON wire), UTC timestamps, opaque IDs, deterministic digests |
| `backend/app/schemas/navigation.py` | G0 shared navigation contracts (`Environment`, `RobotConfig`, `MissionConfig`, `PathResult`, `VerificationResult`, `NavigationMetrics`, `Violation`) |
| `backend/app/schemas/evidence.py` | G0 shared `Claim`, `ClaimRelation`, `ClaimStatus`, `EvidenceRecord` contracts |
| `backend/app/schemas/agent.py` | G0 shared `AgentConfig`, `AgentPhaseRequest`, `AgentPhaseResult`, `AgentProposal`, `Argument`, `ChallengeRecord`, `ResourceUsage`, `ToolExecutionRecord` |
| `backend/app/schemas/events.py` | Canonical `DebateEvent` envelope and `DebateEventType` enum matching `AGENTS.md` Section 11 |
| `backend/app/schemas/judge.py` | `JudgeConfig`, `JudgeWeights`, `MissionPreset`, `MetricAnchor`, `build_scenario_anchors`, `CandidateScoreBreakdown`, `JudgeRawDecision`, `JudgeVerdict` |
| `backend/app/schemas/debate.py` | `ExecutionBudgets`, `BudgetLedger`, `DebateConfig`, `DebateState`, `DebateRound`, `DebateResult`, `HumanInterventionRequest` / `HumanInterventionRecord` |
| `backend/app/schemas/benchmark.py` | `BenchmarkConfig`, `BenchmarkScenario`, `BenchmarkMode`, `BenchmarkRunRecord`, `ModeAggregateStats`, `PairedComparison`, `BenchmarkResult` |
| `backend/app/orchestration/ports.py` | Injected `AgentRuntime`, `NavigationPort`, `EventSink`, `ControlPort`, `JudgeModelPort`, `NoOpEventSink`, `InProcessControlPort` |
| `backend/app/orchestration/reducers.py` | Idempotent conflict-rejecting reducers (`StateConflictError`) and deterministic presentation message sorting |
| `backend/app/orchestration/budgets.py` | Atomic pre-fan-out reservation, judge reserve protection, single reconciliation per `operation_id`, token availability tracking |
| `backend/app/orchestration/state.py` | Serializable `DebateGraphState` `TypedDict`, `GraphRuntimeContext`, and `DebateState`/`DebateResult` projections |
| `backend/app/orchestration/events.py` | `EventEmitter` with deterministic logical `event_id` deduplication and explicit sink failure recording |
| `backend/app/orchestration/validation.py` | Config validation, substantive proposal checks, identical-path grouping, provenance/claim validation, duplicate challenge signature prevention, substantive rebuttal enforcement |
| `backend/app/orchestration/conditions.py` | Adaptive round continuation policy (`decide_round_continuation`) and HITL intervention validation (`apply_human_interventions`) |
| `backend/app/orchestration/nodes/` | LangGraph nodes: `initialize`, `proposals` (`dispatch`/`worker`/`barrier`), `arguments` (`round_start` + `dispatch`/`worker`/`barrier`), `challenges`, `rebuttals`, `refinement`, `evaluation` (`decide_round`/`evaluation`/`judge`/`degraded_insufficient`), `finalize` |
| `backend/app/orchestration/graph.py` | Compiled `StateGraph(DebateGraphState, context_schema=GraphRuntimeContext)` |
| `backend/app/orchestration/runner.py` | Public `run_debate(...)` and `resume_debate(...)` engine entry points |
| `backend/app/evaluation/` | Pure deterministic `eligibility.py`, `normalization.py`, `scoring.py`, `ranking.py`, `claims.py` |
| `backend/app/judge/` | `prompts.py`, `validation.py`, `policy.py`, and `judge.py` (`LangChainJudgeModel` + `JudgeEvaluator`) |
| `backend/app/benchmarks/` | `modes.py` (Mode A/B/C + `FrozenProposalReplayRuntime`), `metrics.py`, `runner.py` (`run_benchmark`) |
| `backend/scripts/run_debate_demo.py` | Standalone CLI runner (requires `--demo-fixtures` when M1/M3 are absent) |

## 2. Compiled LangGraph Workflow

```mermaid
flowchart TD
    START([__start__]) --> initialize
    initialize -.->|valid & active| proposal_dispatch
    initialize -.->|invalid/cancelled| finalize
    proposal_dispatch -.->|Send per agent| proposal_worker
    proposal_dispatch -.->|aborted| finalize
    proposal_worker --> proposal_barrier
    proposal_barrier -.->|"< 2 substantive (competitive)"| degraded_insufficient
    proposal_barrier -.->|"baseline mode (bypass_debate)"| evaluation
    proposal_barrier -.->|">= 2 substantive"| round_start
    degraded_insufficient --> finalize

    round_start -.-> argument_dispatch
    round_start -.->|budget/deadline| evaluation
    round_start -.->|cancelled| finalize

    argument_dispatch -.->|Send per active agent| argument_worker
    argument_dispatch -.-> evaluation
    argument_dispatch -.-> finalize
    argument_worker --> argument_barrier
    argument_barrier --> challenge_dispatch

    challenge_dispatch -.->|Send per active agent| challenge_worker
    challenge_dispatch -.-> evaluation
    challenge_dispatch -.-> finalize
    challenge_worker --> challenge_barrier
    challenge_barrier --> rebuttal_dispatch

    rebuttal_dispatch -.->|Send to targeted owners or comparative mode| rebuttal_worker
    rebuttal_dispatch -.-> rebuttal_barrier
    rebuttal_dispatch -.-> evaluation
    rebuttal_dispatch -.-> finalize
    rebuttal_worker --> rebuttal_barrier
    rebuttal_barrier -.->|rebuttal failed or cancelled| finalize
    rebuttal_barrier -.-> refinement_dispatch

    refinement_dispatch -.->|Send authorized refinements| refinement_worker
    refinement_dispatch -.->|none authorized| decide_round
    refinement_dispatch -.-> finalize
    refinement_worker --> refinement_barrier
    refinement_barrier --> decide_round

    decide_round -.->|continue adaptive round| round_start
    decide_round -.->|stop & evaluate| evaluation
    decide_round -.->|cancelled or rebuttal_failed| finalize

    evaluation -.->|eligible >= 1| judge
    evaluation -.->|eligible == 0| finalize
    judge --> finalize
    finalize --> END([__end__])
```

## 3. Public Engine Entry Points & Integration Contracts

```python
async def run_debate(
    config: DebateConfig,
    runtime: AgentRuntime,
    event_sink: EventSink | None = None,
    control: ControlPort | None = None,
    *,
    judge_model: JudgeModelPort | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
    thread_id: str | None = None,
    navigation_port: NavigationPort | None = None,
    recursion_limit: int | None = None,
) -> DebateResult: ...

async def resume_debate(
    *,
    thread_id: str,
    checkpointer: BaseCheckpointSaver[Any],
    config: DebateConfig,
    runtime: AgentRuntime,
    event_sink: EventSink | None = None,
    control: ControlPort | None = None,
    judge_model: JudgeModelPort | None = None,
    navigation_port: NavigationPort | None = None,
    resume_value: Any = True,
    recursion_limit: int | None = None,
) -> DebateResult: ...
```

### Agent Runtime (`AgentRuntime`)
Consumes Member 1's `AgentRuntime.execute(request: AgentPhaseRequest) -> AgentPhaseResult` protocol.
- During `PROPOSAL`, `visible_proposals`, `visible_candidates`, `visible_evidence`, `visible_messages`, and `visible_challenges` are strictly empty.
- During `ARGUMENT`, `CHALLENGE`, `REBUTTAL`, and `REFINEMENT`, agents receive immutable frozen snapshots of canonical proposals, verified candidates, and validated messages.

### Judge Model Integration (`JudgeModelPort` / `LangChainJudgeModel`)
- `LangChainJudgeModel` wraps any LangChain `BaseChatModel` (such as Member 1's chat provider factory), requesting structured `JudgeRawDecision` output with JSON parsing fallback and extracting token counts without inventing unavailable metadata.
- `JudgeEvaluator` enforces deterministic validation (`validate_judge_decision`), performs at most one bounded structured repair within `max_judge_calls`, and falls back explicitly (`fallback_used=True`, `degraded_ai_judgment=True`, `outcome=selected_with_fallback`, `status=completed_degraded`) if validation or provider calls fail.

## 4. Scoring Formula, Normalization & Verdict Policy

1. **Eligibility Filtering** (`app/evaluation/eligibility.py`): Rejects missing canonical evidence, mismatched agent/candidate provenance, stale `environment_revision`, hash mismatches, `outcome != found`, `valid == False`, unmet goal/checkpoints, hard constraint violations, or missing/non-finite metrics.
2. **Metric Normalization** (`app/evaluation/normalization.py`): Uses fixed pre-run scenario `MetricAnchor(lower, upper, direction)` bounds:
   - Lower-is-better (`distance_m`, `travel_time_s`, `turns`, `energy`, `compute_ms`): `clamp((U - x) / (U - L), 0, 1)`
   - Higher-is-better (`min_clearance_m`): `clamp((x - L) / (U - L), 0, 1)`
   - Equal bounds (`U == L`): returns neutral `0.5` (`neutral_zero_range_utility`).
3. **Weighted Score** (`app/evaluation/scoring.py`): Nonnegative weights normalized to sum to `1.0`; `score = 100 * sum(normalized_weight * utility)`.
4. **Tie-Breaking** (`app/evaluation/ranking.py`): Higher `min_clearance_m`, lower `distance_m`, stable `candidate_id` (default `clearance_then_distance_then_id`).
5. **Judge Policy** (`app/judge/validation.py`): Must select an eligible current-revision candidate with `score >= top_score - score_tolerance` (default `2.0`), cite existing verified evidence, match numeric claims within tolerance, and supply `override_justification` if picking below rank #1.

## 5. Failure Outcomes, Events, Controls & Benchmarks

- **Status vs Outcome**: `ExecutionStatus` (`initialized`, `running`, `paused`, `cancelling`, `cancelled`, `completed`, `completed_degraded`, `failed`) is separate from `JudgeDecisionOutcome` (`selected`, `selected_with_fallback`, `no_feasible_candidate`, `search_limit`, `proven_infeasible`, `invalid_candidates`, `execution_failure`).
- **Events**: Conforms to `AGENTS.md` envelope (`v`, `eventId`, `sessionId`, `attempt`, `environmentRevision`, `type`, `timestamp`, `round`, `agentId`, `payload`). Deduplicates by deterministic `event_id`; does **not** emit platform-owned `debate.completed` prior to durable archival.
- **Controls & Checkpointing**: Cooperative `pause_mode="wait"` or LangGraph `interrupt(...)` (`pause_mode="interrupt"`) with `InMemorySaver` or injected `BaseCheckpointSaver`, cooperative cancellation prior to external dispatches, and validated HITL `HumanInterventionRequest` handling (`manual_override` recorded separately and eligible-only).
- **Benchmarks**: Mode A (`single_agent_baseline`), Mode B (`multi_agent_no_debate`), Mode C (`competitive_debate`) sharing identical scenario, constraints, anchors, and judge config; optional frozen proposal reuse between B and C; paired comparisons including failures and null results honestly.

## 6. Requirement Traceability Checklist

| Requirement | Description | Primary Files | Supporting Tests | Status |
|---|---|---|---|---|
| C01 | Dynamic multi-agent support (2–8 configurable agents) | `schemas/debate.py`, `orchestration/graph.py`, `orchestration/nodes/proposals.py` | `test_graph_state_and_reducers.py`, `test_debate_end_to_end.py` | Verified (fixtures) |
| C02 | Independent isolated proposal phase & barrier | `orchestration/nodes/proposals.py`, `orchestration/validation.py` | `test_graph_orchestration.py` | Verified (fixtures); awaiting M1/M3 |
| C03 | Structured arguments, challenges, mandatory rebuttal | `orchestration/nodes/arguments.py`, `challenges.py`, `rebuttals.py` | `test_graph_orchestration.py`, `test_debate_end_to_end.py` | Verified (fixtures) |
| C05 | AI judge evaluation, validation & deterministic fallback | `judge/judge.py`, `judge/validation.py`, `judge/policy.py`, `judge/prompts.py` | `test_judge_and_validation.py`, `test_debate_end_to_end.py` | Verified (fake & `GenericFakeChatModel`); opt-in real smoke |
| C06 | Complete public debate history & event trace | `orchestration/state.py`, `orchestration/events.py`, `schemas/events.py` | `test_controls_and_events.py`, `test_debate_end_to_end.py` | Verified (fixtures) |
| C07 | Three-arm benchmark comparison vs baselines | `benchmarks/modes.py`, `benchmarks/metrics.py`, `benchmarks/runner.py` | `test_benchmark_modes.py`, `test_debate_end_to_end.py` | Verified (fixtures) |
| B01 | Adaptive bounded debate rounds & stop reasons | `orchestration/conditions.py`, `orchestration/budgets.py`, `orchestration/nodes/evaluation.py` | `test_graph_orchestration.py`, `test_graph_state_and_reducers.py` | Verified (fixtures) |
| B02 | Evidence-backed claims & claim quarantine | `evaluation/claims.py`, `orchestration/validation.py` | `test_scoring_and_eligibility.py`, `test_graph_orchestration.py` | Verified (fixtures) |
| B03 | Dynamic judge priorities & mission presets | `schemas/judge.py`, `evaluation/normalization.py`, `evaluation/scoring.py`, `evaluation/ranking.py` | `test_scoring_and_eligibility.py`, `test_debate_end_to_end.py` | Verified |
| B04 | Multi-scenario & edge-case tests | `tests/fixtures/scenarios.py`, `benchmarks/runner.py` | `test_benchmark_modes.py`, `test_scoring_and_eligibility.py` | Verified (fixtures); awaiting M3 scenarios |
| F02 | Configurable agent count/objectives/planners | `schemas/agent.py`, `schemas/debate.py`, `orchestration/nodes/initialize.py` | `test_graph_state_and_reducers.py`, `test_debate_end_to_end.py` | Verified |
| F03 | Configurable judge weights & mission presets | `schemas/judge.py`, `evaluation/scoring.py` | `test_scoring_and_eligibility.py` | Verified |
| F07 | Paired three-arm benchmarking & fairness | `benchmarks/modes.py`, `benchmarks/metrics.py`, `benchmarks/runner.py` | `test_benchmark_modes.py` | Verified (fixtures) |
| F08 | Evidence-driven refinement preserving original paths | `orchestration/nodes/refinement.py`, `orchestration/reducers.py` | `test_graph_orchestration.py`, `test_debate_end_to_end.py` | Verified (fixtures) |
| F09 (graph) | HITL interventions & eligible-only manual override | `orchestration/conditions.py`, `orchestration/nodes/finalize.py` | `test_controls_and_events.py` | Verified |

## 7. Running & Testing Commands

```bash
# Run standalone demo (fixture mode when M1/M3 are absent)
cd backend
uv run --no-sync python scripts/run_debate_demo.py --demo-fixtures --agents 3 --judge-preset emergency --compare-benchmarks

# Run Member 2 unit and integration test suites
uv run --no-sync pytest tests/unit tests/integration/test_debate_end_to_end.py tests/integration/test_real_provider_smoke.py -v

# Run Ruff lint check across backend
uv run --no-sync ruff check .
```

## 8. Environment Variables, Limitations & Remaining Cross-Member Work

- **Optional Real-Provider Smoke Env Vars**: `ROBODEBATE_RUN_REAL_LLM_TESTS=1`, `GROQ_API_KEY`, `LLM_MODEL_ID` (requires Member 1's `langchain-groq` provider dependency; skipped automatically when unset).
- **Remaining Cross-Member Dependencies**:
  1. **Member 1 (`app/agents/`, `app/prompts/`, `app/tools/`)**: Not yet implemented in repo. Production integration awaits M1's concrete `AgentRuntime` and chat provider factory.
  2. **Member 3 (`app/navigation/`, `app/algorithms/`, `app/verification/`, `app/simulation/`)**: Not yet implemented in repo. Shared G0 contracts were established in `app/schemas/navigation.py`.
  3. **Platform Owner (API, Redis Streams, ARQ worker, MongoDB archival)**: Injects Redis checkpointer, `EventSink`, and `ControlPort` adapters into `run_debate` / `resume_debate` and emits `debate.completed` after durable archival.
