#!/usr/bin/env python3
"""Standalone CLI runner exercising the complete RoboDebate LangGraph engine.

Runs completely independently of FastAPI, MongoDB, Redis, and the frontend.
When Member 1's agent runtime or Member 3's navigation engine are not yet available,
explicitly requires `--demo-fixtures` and labels all output as deterministic fixture mode.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.benchmarks import run_benchmark  # noqa: E402
from app.orchestration import InProcessControlPort, run_debate  # noqa: E402
from app.schemas.benchmark import BenchmarkBudgetPolicy, BenchmarkConfig, BenchmarkScenario  # noqa: E402
from app.schemas.judge import MissionPreset  # noqa: E402


def _has_real_member1_and_member3() -> bool:
    m1_spec = importlib.util.find_spec("app.agents.runtime")
    m3_spec = importlib.util.find_spec("app.navigation.planner")
    return m1_spec is not None and m3_spec is not None


async def _run_cli(args: argparse.Namespace) -> int:
    real_available = _has_real_member1_and_member3()
    if not real_available and not args.demo_fixtures:
        print(
            "ERROR: Member 1 (app.agents.runtime) and/or Member 3 (app.navigation.planner) are "
            "not yet implemented in this repository.\n"
            "Pass --demo-fixtures to run in explicitly labeled fixture demonstration mode.",
            file=sys.stderr,
        )
        return 2

    if args.demo_fixtures:
        from tests.fixtures.fake_runtime import (
            FakeAgentRuntime,
            FakeJudgeModel,
            RecordingEventSink,
        )
        from tests.fixtures.scenarios import make_debate_config

        print("=" * 72)
        print("ROBODEBATE STANDALONE ENGINE — [DEMO FIXTURE MODE]")
        print("NOTE: Using deterministic test fixtures (not live LLM or Member 3 planner).")
        print("=" * 72)

        preset = MissionPreset(args.judge_preset)
        config = make_debate_config(
            session_id=args.session_id,
            agent_count=args.agents,
            preset=preset,
            max_rounds=args.max_rounds,
        )
        runtime = FakeAgentRuntime()
        judge_model = FakeJudgeModel()
        sink = RecordingEventSink()
        control = InProcessControlPort()

        result = await run_debate(
            config,
            runtime,
            sink,
            control,
            judge_model=judge_model,
        )

        print(
            f"\nSession ID: {result.session_id} | Status: {result.status.value} | "
            f"Stop: {result.stop_reason.value}"
        )
        print(f"Agents ({len(config.agents)}): {', '.join(a.agent_id for a in config.agents)}")
        print(
            f"Rounds executed: {len(result.rounds)} | "
            f"Rebuttal satisfied: {result.rebuttal_satisfied}"
        )

        print("\n--- Public Execution Events ---")
        for idx, evt in enumerate(sink.events, start=1):
            print(
                f"  {idx:02d}. [r{evt.round}] {evt.type:<24s} "
                f"agent={evt.agent_id or 'orchestrator'} id={evt.event_id}"
            )

        print("\n--- Proposals & Verified Candidates ---")
        for cid, cand in result.candidates.items():
            m = cand.verification.metrics
            parent = (
                f" (refined from {cand.parent_candidate_id})" if cand.parent_candidate_id else ""
            )
            if m:
                print(
                    f"  - {cid} [{cand.agent_id}]{parent}: valid={cand.verification.valid} "
                    f"dist={m.distance_m:.2f}m time={m.travel_time_s:.2f}s turns={m.turns} "
                    f"clearance={m.min_clearance_m:.2f}m ev={cand.verification.evidence_id}"
                )

        print("\n--- Challenges & Rebuttals ---")
        for ch in result.challenges:
            print(
                f"  - Challenge {ch.challenge_id} (r{ch.round}): {ch.challenger_agent_id} -> "
                f"{ch.target_agent_id} [{ch.status}] | {ch.explanation}"
            )
        for msg in result.messages:
            if msg.phase.value == "rebuttal":
                target_ref = (
                    msg.response_to or msg.target_candidate_id or msg.target_agent_id or "peer"
                )
                print(
                    f"  - Rebuttal {msg.message_id} (r{msg.round}) by {msg.speaker_id} "
                    f"to {target_ref}: {msg.summary}"
                )

        if result.verdict:
            print("\n--- Candidate Rankings ---")
            for item in result.verdict.ranked_candidates:
                print(
                    f"  #{item.rank}: {item.candidate_id} ({item.agent_id}) -> "
                    f"score={item.total_score:.2f}/100"
                )
            print("\n--- Final Judge Verdict ---")
            print(f"  Outcome: {result.verdict.outcome.value}")
            print(f"  Selected Candidate: {result.verdict.selected_candidate_id}")
            print(f"  Fallback Used: {result.verdict.fallback_used}")
            print(f"  Rationale: {result.verdict.rationale}")

        if args.compare_benchmarks:
            bench_cfg = BenchmarkConfig(
                benchmark_id="demo_bench_01",
                name="Standalone Demo Three-Arm Benchmark",
                scenarios=[
                    BenchmarkScenario(
                        scenario_id="corridor_tradeoff",
                        name="Tradeoff Corridor",
                        environment=config.environment,
                        robot=config.robot,
                        mission=config.mission,
                        agents=config.agents,
                        judge=config.judge,
                        budgets=config.budgets,
                        seeds=[42],
                    )
                ],
                budget_policy=BenchmarkBudgetPolicy.MATCHED_BUDGET,
                is_synthetic_fixture=True,
            )
            bench_res = await run_benchmark(
                bench_cfg,
                FakeAgentRuntime(),
                judge_model=FakeJudgeModel(),
            )
            print("\n--- Benchmark Summary (Synthetic Fixtures) ---")
            for mode, stats in bench_res.aggregates_by_mode.items():
                print(
                    f"  {mode.value}: runs={stats.total_runs} "
                    f"valid_rate={stats.valid_candidate_rate:.2f} "
                    f"mean_score={stats.score_stats.mean} "
                    f"mean_model_calls={stats.model_calls_stats.mean}"
                )

        if args.output_json:
            out_path = Path(args.output_json)
            out_path.write_text(
                json.dumps(result.model_dump(mode="json", by_alias=True), indent=2),
                encoding="utf-8",
            )
            print(f"\nExported DebateResult JSON to {out_path}")

        return 0

    print(
        "Real Member 1/Member 3 integration detected; wire runtime factory before invoking.",
        file=sys.stderr,
    )
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="RoboDebate standalone LangGraph execution CLI")
    parser.add_argument("--session-id", default="standalone_demo_01", help="Debate session ID")
    parser.add_argument(
        "--agents", type=int, default=3, choices=range(2, 9), help="Number of agents (2-8)"
    )
    parser.add_argument(
        "--judge-preset",
        default="balanced",
        choices=["balanced", "warehouse", "emergency", "inspection"],
        help="Judge mission priority preset",
    )
    parser.add_argument(
        "--max-rounds", type=int, default=3, choices=range(1, 6), help="Max debate rounds (1-5)"
    )
    parser.add_argument(
        "--demo-fixtures",
        action="store_true",
        help="Run with explicitly labeled deterministic test fixtures when M1/M3 are unavailable",
    )
    parser.add_argument(
        "--compare-benchmarks",
        action="store_true",
        help="Also run three-arm Mode A/B/C benchmark comparison",
    )
    parser.add_argument(
        "--output-json", default=None, help="Optional path to write JSON DebateResult"
    )

    args = parser.parse_args()
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
