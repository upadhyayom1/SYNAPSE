# Member 2 Implementation — LangGraph Debate & Decision Engine

> Authoritative implementation guide and requirement traceability record for Member 2's RoboDebate orchestration, evaluation, judging, and benchmarking subsystem. Does not replace root [AGENTS.md](../AGENTS.md) or [MEMBER_1_AGENT_AND_TOOL_ENGINE.md](../personal/MEMBER_1_AGENT_AND_TOOL_ENGINE.md) / [MEMBER_2_DEBATE_AND_JUDGE_ENGINE.md](../personal/MEMBER_2_DEBATE_AND_JUDGE_ENGINE.md).

## 1. Architecture Summary

The Member 2 engine implements a pure-Python, transport-independent, checkpoint-capable multi-agent navigation decision workflow using **LangGraph (`StateGraph`)** and **Pydantic v2** contracts unified with Member 1 (`BoundedAgentRuntime`) and Member 3 (`GridNavigationPortAdapter` / `GridEnvironment`). It runs standalone without FastAPI, MongoDB, Redis, or the frontend, while exposing typed dependency-injection ports (`AgentRuntime`, `JudgeModelPort`, `EventSink`, `ControlPort`, `NavigationPort`, and LangGraph `BaseCheckpointSaver`).

### Implemented Module Responsibilities

| Module | Purpose |
|---|---|
| `backend/app/schemas/common.py` | Member 1/2 shared `RoboBaseModel` / `CamelModel` base config (`snake_case` Python / `camelCase` JSON wire), UTC timestamps, `new_opaque_id`/`new_id`, `stable_digest`, core enums (`MovementMode`, `ObjectiveType`, `PlannerType`, `DebatePhase`, `ExecutionStatus`) |
| `backend/app/schemas/navigation.py` | Member 1/3 canonical navigation contracts (`EnvironmentSummary`, `MissionConstraints`, `PathResultAdapter`, `PathSearchStatus`, `VerificationResultAdapter`, `VerifiedMetrics`, `ViolationRecord`, `GeneratePathRequest`, `EvaluatePathRequest`) |
| `backend/app/schemas/agent.py` | Member 1 canonical `ModelProfile`, `AgentConfig`, `ExecutionBudget`, `UsageMetrics` (with `tokens_available`), `SafeAgentError` |
| `backend/app/schemas/debate.py` | Member 1 canonical `Claim`, `AgentProposal`, `Argument`, `ArgumentType`, `RequestedAction`, `RoundRequest`, `AgentPhaseRequest`, `AgentPhaseResult` |
| `backend/app/schemas/trace.py` | Member 1 canonical `ToolCallRecord`, `RejectedClaimRecord`, `AgentExecutionTrace` |
| `backend/app/schemas/evidence.py` | `ClaimStatus`, `EvidenceRecord` wrapping `VerificationResultAdapter` with operation provenance |
| `backend/app/schemas/events.py` | Canonical `DebateEvent` envelope and `DebateEventType` enum matching `AGENTS.md` Section 11 |
| `backend/app/schemas/judge.py` | `JudgeConfig`, `JudgeWeights`, `MissionPreset`, `MetricAnchor`, `build_scenario_anchors`, `CandidateScoreBreakdown`, `JudgeRawDecision`, `JudgeVerdict` |
| `backend/app/schemas/orchestration.py` | Member 2 outer-graph contracts: `DebateStatus`, `OrchestrationPhase`, `StopReason`, `ExperimentMode`, `ExecutionBudgets`, `BudgetLedger`, `AgentFailureRecord`, `RecordedArgument`, `ChallengeRecord`, `RefinementRequest`, `DebateRound`, `DebateConfig`, `DebateState`, `DebateResult`, `HumanInterventionRequest` / `HumanInterventionRecord` |
| `backend/app/schemas/benchmark.py` | `BenchmarkConfig`, `BenchmarkScenario`, `BenchmarkMode`, `BenchmarkRunRecord`, `ModeAggregateStats`, `PairedComparison`, `BenchmarkResult` |
| `backend/app/orchestration/ports.py` | Re-exports M1 `AgentRuntime`/`NavigationPort`; implements `RecordingNavigationPort` (capturing `PathResultAdapter`s from M1/M3 tool calls), `EventSink`, `ControlPort`, `JudgeModelPort`, `NoOpEventSink`, `InProcessControlPort` |
| `backend/app/orchestration/reducers.py` | Idempotent conflict-rejecting reducers (`StateConflictError`) and deterministic presentation ordering |
| `backend/app/orchestration/budgets.py` | Atomic pre-fan-out reservation into M1 `ExecutionBudget`s, fair-share parallel model call allowance (`compute_phase_model_allowance`), judge reserve protection, single reconciliation per `operation_id`, token availability tracking |
| `backend/app/orchestration/state.py` | Serializable `DebateGraphState` `TypedDict`, `GraphRuntimeContext`, and `DebateState`/`DebateResult` projections |
| `backend/app/orchestration/events.py` | `EventEmitter` with deterministic logical `event_id` deduplication and explicit sink failure recording |
| `backend/app/orchestration/validation.py` | Config validation, substantive proposal checks on `PathResultAdapter`, identical-path grouping, provenance/claim validation returning `RecordedArgument`, duplicate challenge signature prevention, substantive rebuttal enforcement |
| `backend/app/orchestration/conditions.py` | Adaptive round continuation policy (`decide_round_continuation`) and HITL intervention validation (`apply_human_interventions`) |
| `backend/app/orchestration/nodes/` | LangGraph nodes: `common` (`execute_worker_phase`, `build_agent_phase_request`, `scope_tool_records`), `initialize`, `proposals`, `arguments` (`round_start` + argument barrier), `challenges`, `rebuttals`, `refinement`, `evaluation` (`decide_round`/`evaluation`/`judge`/`degraded_insufficient`), `finalize` |
| `backend/app/orchestration/graph.py` | Compiled `StateGraph(DebateGraphState, context_schema=GraphRuntimeContext)` |
| `backend/app/orchestration/runner.py` | Public `run_debate(...)` and `resume_debate(...)` engine entry points (auto-wraps/restores `runtime._navigation` in `RecordingNavigationPort` cleanly) |
| `backend/app/evaluation/` | Pure deterministic `eligibility.py`, `normalization.py`, `scoring.py`, `ranking.py`, `claims.py` over M1/M3 `PathResultAdapter` and `VerificationResultAdapter` |
| `backend/app/judge/` | `prompts.py`, `validation.py`, `policy.py`, and `judge.py` (`LangChainJudgeModel` + `JudgeEvaluator`) |
| `backend/app/benchmarks/` | `modes.py` (Mode A/B/C + `FrozenProposalReplayRuntime`), `metrics.py`, `runner.py` (`run_benchmark`) |
| `backend/scripts/run_debate_demo.py` | Standalone CLI supporting both `--demo-fixtures` and `--real-m1-m3` (`--live-llm` optional) |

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

## 3. Public Engine Entry Points & Cross-Member Integration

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

### Member 1 (`BoundedAgentRuntime`) & Member 3 (`GridNavigationPortAdapter`) Integration
- Consumes Member 1's `AgentRuntime.execute(request: AgentPhaseRequest) -> AgentPhaseResult` protocol via `build_agent_phase_request(...)`.
- During `PROPOSAL`, `own_proposal` is `None` and `own_candidates`, `public_proposals`, `public_candidates`, `incoming_challenges`, and `evidence_catalog` are strictly empty.
- During `ARGUMENT`, `CHALLENGE`, `REBUTTAL`, and `REFINEMENT`, agents receive immutable frozen snapshots of canonical proposals, `PathResultAdapter`s, `VerificationResultAdapter` evidence catalogs, and `ChallengeRecord.to_incoming_argument(...)` messages.
- `run_debate` / `resume_debate` transparently wrap `runtime._navigation` in `RecordingNavigationPort` (and restore the original port in `finally`) so all `PathResultAdapter` and `VerificationResultAdapter` artifacts generated by M1 tools (`GridNavigationPortAdapter` / M3 algorithms) are deterministically captured at proposal and refinement barriers without modifying Member 1's runtime.
- Barrier nodes scope LLM-provided `tool_call_id`s by `operation_id` (`scope_tool_records`) to guarantee idempotent replay without cross-agent key collisions.

### Judge Model Integration (`JudgeModelPort` / `LangChainJudgeModel`)
- `LangChainJudgeModel` wraps any LangChain `BaseChatModel`, requesting structured `JudgeRawDecision` output with JSON parsing fallback and extracting `UsageMetrics` token counts without inventing unavailable metadata.
- `JudgeEvaluator` enforces deterministic validation (`validate_judge_decision`), performs at most one bounded structured repair within `max_judge_calls`, and falls back explicitly (`fallback_used=True`, `degraded_ai_judgment=True`, `outcome=selected_with_fallback`, `status=completed_degraded`) on failure.

## 4. Scoring Formula, Normalization & Verdict Policy

1. **Eligibility Filtering** (`app/evaluation/eligibility.py`): Rejects missing canonical evidence, mismatched agent/candidate provenance, stale `environment_revision`, non-`found` `PathSearchStatus`, empty or endpoint-mismatched paths, `valid == False`, error-severity `ViolationRecord`s, or missing/non-finite metrics.
2. **Metric Normalization** (`app/evaluation/normalization.py`): Uses fixed pre-run scenario `MetricAnchor(lower, upper, direction)` bounds computed by `build_scenario_anchors(environment_summary, mission_constraints)`:
   - Lower-is-better (`distance_m`, `travel_time_s`, `turns`, `energy`, `compute_ms`): `clamp((U - x) / (U - L), 0, 1)`
   - Higher-is-better (`min_clearance_m`): `clamp((x - L) / (U - L), 0, 1)`
   - Equal bounds (`U == L`): returns neutral `0.5` (`neutral_zero_range_utility`).
3. **Weighted Score** (`app/evaluation/scoring.py`): Nonnegative weights normalized to sum to `1.0`; `score = 100 * sum(normalized_weight * utility)`.
4. **Tie-Breaking** (`app/evaluation/ranking.py`): Higher `min_clearance_m`, lower `distance_m`, stable `candidate_id` (default `clearance_then_distance_then_id`).
5. **Judge Policy** (`app/judge/validation.py`): Must select an eligible current-revision candidate with `score >= top_score - score_tolerance` (default `2.0`), cite existing verified evidence, match numeric claims within tolerance, and supply `override_justification` if picking below rank #1.

## 5. Failure Outcomes, Events, Controls & Benchmarks

- **Status vs Outcome**: `DebateStatus` (`initialized`, `running`, `paused`, `cancelling`, `cancelled`, `completed`, `completed_degraded`, `failed`) is separate from M1 phase `ExecutionStatus` (`success`, `no_candidate`, `invalid_output`, `provider_error`, `budget_exhausted`, `cancelled`) and `JudgeDecisionOutcome` (`selected`, `selected_with_fallback`, `no_feasible_candidate`, `search_limit`, `proven_infeasible`, `invalid_candidates`, `execution_failure`).
- **Events**: Conforms to `AGENTS.md` envelope (`v`, `eventId`, `sessionId`, `attempt`, `environmentRevision`, `type`, `timestamp`, `round`, `agentId`, `payload`). Deduplicates by deterministic `event_id`; does **not** emit platform-owned `debate.completed` prior to durable archival.
- **Controls & Checkpointing**: Cooperative `pause_mode="wait"` or LangGraph `interrupt(...)` (`pause_mode="interrupt"`) with `InMemorySaver` or injected `BaseCheckpointSaver`, cooperative cancellation prior to external dispatches, and validated HITL `HumanInterventionRequest` handling (`manual_override` recorded separately and eligible-only).
- **Benchmarks**: Mode A (`single_agent_baseline`), Mode B (`multi_agent_no_debate`), Mode C (`competitive_debate`) sharing identical scenario, constraints, anchors, and judge config; optional frozen proposal reuse (`FrozenProposalReplayRuntime` + `RecordingNavigationPort.record_external_candidate`); paired comparisons reporting failures and null results honestly.

## 6. Requirement Traceability Checklist

| Requirement | Description | Primary Files | Supporting Tests | Status |
|---|---|---|---|---|
| C01 | Dynamic multi-agent support (2–8 configurable agents) | `schemas/orchestration.py`, `orchestration/graph.py`, `orchestration/nodes/proposals.py` | `test_graph_state_and_reducers.py`, `test_debate_end_to_end.py` | Verified |
| C02 | Independent isolated proposal phase & barrier | `orchestration/nodes/proposals.py`, `orchestration/validation.py`, `orchestration/ports.py` | `test_graph_orchestration.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (M1+M2+M3) |
| C03 | Structured arguments, challenges, mandatory rebuttal | `orchestration/nodes/arguments.py`, `challenges.py`, `rebuttals.py` | `test_graph_orchestration.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (M1+M2+M3) |
| C05 | AI judge evaluation, validation & deterministic fallback | `judge/judge.py`, `judge/validation.py`, `judge/policy.py`, `judge/prompts.py` | `test_judge_and_validation.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (scripted & `GenericFakeChatModel`; opt-in live smoke) |
| C06 | Complete public debate history & event trace | `orchestration/state.py`, `orchestration/events.py`, `schemas/events.py` | `test_controls_and_events.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified |
| C07 | Three-arm benchmark comparison vs baselines | `benchmarks/modes.py`, `benchmarks/metrics.py`, `benchmarks/runner.py` | `test_benchmark_modes.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (M1+M2+M3) |
| B01 | Adaptive bounded debate rounds & stop reasons | `orchestration/conditions.py`, `orchestration/budgets.py`, `orchestration/nodes/evaluation.py` | `test_graph_orchestration.py`, `test_graph_state_and_reducers.py` | Verified |
| B02 | Evidence-backed claims & claim quarantine | `evaluation/claims.py`, `orchestration/validation.py` | `test_scoring_and_eligibility.py`, `test_graph_orchestration.py` | Verified |
| B03 | Dynamic judge priorities & mission presets | `schemas/judge.py`, `evaluation/normalization.py`, `evaluation/scoring.py`, `evaluation/ranking.py` | `test_scoring_and_eligibility.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (M1+M2+M3) |
| B04 | Multi-scenario & edge-case tests | `tests/fixtures/scenarios.py`, `benchmarks/runner.py`, `test_m1_m2_m3_langgraph_integration.py` | `test_benchmark_modes.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified |
| F02 | Configurable agent count/objectives/planners | `schemas/agent.py`, `schemas/orchestration.py`, `orchestration/nodes/initialize.py` | `test_graph_state_and_reducers.py`, `test_debate_end_to_end.py` | Verified |
| F03 | Configurable judge weights & mission presets | `schemas/judge.py`, `evaluation/scoring.py` | `test_scoring_and_eligibility.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified |
| F07 | Paired three-arm benchmarking & fairness | `benchmarks/modes.py`, `benchmarks/metrics.py`, `benchmarks/runner.py` | `test_benchmark_modes.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified |
| F08 | Evidence-driven refinement preserving original paths | `orchestration/nodes/refinement.py`, `orchestration/reducers.py` | `test_graph_orchestration.py`, `test_m1_m2_m3_langgraph_integration.py` | Verified (M1+M2+M3) |
| F09 (graph) | HITL interventions & eligible-only manual override | `orchestration/conditions.py`, `orchestration/nodes/finalize.py` | `test_controls_and_events.py` | Verified |

## 7. Running & Testing Commands

```bash
cd backend

# Standalone CLI with real Member 1 + Member 3 integration (scripted FakeChatModel by default)
uv run --no-sync python scripts/run_debate_demo.py --real-m1-m3 --agents 3 --judge-preset balanced

# Standalone CLI in explicitly labeled deterministic fixture mode + three-arm benchmark
uv run --no-sync python scripts/run_debate_demo.py --demo-fixtures --agents 3 --judge-preset emergency --compare-benchmarks

# Unit + M1/M2/M3 integration test suite
uv run --no-sync pytest tests/unit tests/integration/test_debate_end_to_end.py tests/integration/test_agent_navigation_integration.py tests/integration/test_m1_m2_m3_langgraph_integration.py tests/integration/test_real_provider_smoke.py -v

# Ruff lint check on Member 1 & Member 2 modules
uv run --no-sync ruff check app/evaluation app/judge app/orchestration app/benchmarks app/schemas app/agents app/prompts app/tools scripts/run_debate_demo.py tests/fixtures tests/unit/test_graph_state_and_reducers.py tests/unit/test_graph_orchestration.py tests/unit/test_scoring_and_eligibility.py tests/unit/test_judge_and_validation.py tests/unit/test_controls_and_events.py tests/unit/test_benchmark_modes.py tests/integration/test_debate_end_to_end.py tests/integration/test_m1_m2_m3_langgraph_integration.py tests/integration/test_real_provider_smoke.py
```

## 8. Environment Variables, Limitations & Remaining Cross-Member Work

- **Optional Real-Provider Smoke Env Vars**: `ROBODEBATE_RUN_REAL_LLM_TESTS=1`, `GROQ_API_KEY`, `LLM_MODEL_ID` (skipped automatically when unset).
- **Remaining Cross-Member Work**:
  - **Platform Owner (API, Redis Streams, ARQ worker, MongoDB archival)**: Injects Redis checkpointer, `EventSink`, and `ControlPort` adapters into `run_debate` / `resume_debate`, exposes REST/SSE endpoints, and emits `debate.completed` after durable archival. Live Docker/DB tests (`test_infrastructure_live.py`) require running Docker Compose / MongoDB / Redis services.
