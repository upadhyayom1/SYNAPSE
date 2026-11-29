#!/usr/bin/env python3
"""Standalone CLI runner exercising the complete RoboDebate LangGraph engine.

Runs completely independently of FastAPI, MongoDB, Redis, and the frontend.
Supports both:
  - `--demo-fixtures`: deterministic Member 2 test fixtures (`FakeAgentRuntime` / `FakeJudgeModel`)
  - `--real-m1-m3`: real Member 1 `BoundedAgentRuntime` + real Member 3 `GridNavigationPortAdapter`
    (with scripted `FakeChatModel` by default, or live Groq/Gemini when `--live-llm` is set).
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.benchmarks import run_benchmark  # noqa: E402
from app.orchestration import InProcessControlPort, run_debate  # noqa: E402
from app.schemas.agent import AgentConfig  # noqa: E402
from app.schemas.benchmark import BenchmarkBudgetPolicy, BenchmarkConfig, BenchmarkScenario  # noqa: E402
from app.schemas.common import MovementMode  # noqa: E402
from app.schemas.judge import JudgeConfig, MissionPreset  # noqa: E402
from app.schemas.navigation import MissionConstraints  # noqa: E402
from app.schemas.orchestration import DebateConfig, DebateResult, ExecutionBudgets  # noqa: E402


def _has_real_member1_and_member3() -> bool:
    m1_spec = importlib.util.find_spec("app.agents.runtime")
    m3_spec = importlib.util.find_spec("app.navigation.grid")
    return m1_spec is not None and m3_spec is not None


def _print_result_summary(result: DebateResult, *, event_count: int, events: list[Any]) -> None:
    print(
        f"\nSession ID: {result.session_id} | Status: {result.status.value} | "
        f"Stop: {result.stop_reason.value}"
    )
    print(
        f"Agents ({len(result.config.agents)}): "
        f"{', '.join(a.agent_id for a in result.config.agents)}"
    )
    print(
        f"Rounds executed: {len(result.rounds)} | "
        f"Rebuttal satisfied: {result.rebuttal_satisfied}"
    )

    if event_count:
        print("\n--- Public Execution Events ---")
        for idx, evt in enumerate(events, start=1):
            print(
                f"  {idx:02d}. [r{evt.round}] {evt.type:<24s} "
                f"agent={evt.agent_id or 'orchestrator'} id={evt.event_id}"
            )

    print("\n--- Proposals & Verified Candidates ---")
    for cid, cand in result.candidates.items():
        parent = (
            f" (refined from {cand.parent_candidate_id})" if cand.parent_candidate_id else ""
        )
        ver = cand.verification
        m = ver.metrics if ver is not None else None
        if ver is not None and m is not None:
            print(
                f"  - {cid} [{cand.agent_id}]{parent}: valid={ver.valid} "
                f"dist={m.distance_m:.2f}m time={m.travel_time_s:.2f}s turns={m.turns} "
                f"clearance={m.min_clearance_m:.2f}m ev={ver.evidence_id}"
            )
        else:
            print(f"  - {cid} [{cand.agent_id}]{parent}: status={cand.status.value}")

    print("\n--- Challenges & Rebuttals ---")
    for ch in result.challenges:
        print(
            f"  - Challenge {ch.challenge_id} (r{ch.round_number}): "
            f"{ch.challenger_agent_id} -> {ch.target_agent_id} [{ch.status}] | {ch.explanation}"
        )
    for rec in result.messages:
        msg = rec.argument
        if msg.phase.value == "rebuttal":
            target_ref = (
                msg.response_to_message_id
                or msg.target_candidate_id
                or msg.target_agent_id
                or "peer"
            )
            print(
                f"  - Rebuttal {msg.message_id} (r{msg.round_number}) by {msg.speaker_id} "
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


async def _run_real_m1_m3(args: argparse.Namespace) -> int:
    from langchain_core.messages import AIMessage

    from app.agents import (
        AgentFactory,
        BoundedAgentRuntime,
        FakeChatModel,
        GridNavigationPortAdapter,
        build_default_agent_configs,
    )
    from app.core.config import Settings
    from app.navigation.grid import GridEnvironment
    from app.navigation.grid import MovementMode as GridMovement
    from app.schemas.agent import ModelProfile
    from tests.fixtures.fake_runtime import FakeJudgeModel, RecordingEventSink

    print("=" * 72)
    print(
        "ROBODEBATE STANDALONE ENGINE — [REAL M1+M3 INTEGRATION MODE"
        + (" (LIVE LLM)" if args.live_llm else " (SCRIPTED FAKE LLM)")
        + "]"
    )
    print("=" * 72)

    env = GridEnvironment(
        rows=6,
        cols=6,
        movement=GridMovement.FOUR_DIRECTIONS,
        start=(0, 0),
        goal=(0, 5),
    )
    for col in (1, 2, 3, 4):
        env.set_cell((0, col), risk_score=8.0)
    env.add_obstacle((1, 2))
    env.add_obstacle((2, 3))

    constraints = MissionConstraints(
        environment_revision=env.version,
        mission_profile=args.judge_preset,
        allowed_movement=MovementMode.FOUR,
        robot_radius_m=0.25,
        robot_speed_mps=1.5,
        turn_delay_s=0.5,
        min_clearance_m=0.0,
    )
    nav = GridNavigationPortAdapter(
        env,
        environment_id="demo_real_corridor",
        cell_size_m=1.0,
        constraints=constraints,
    )
    env_summary = await nav.get_environment_summary(args.session_id, env.version)

    settings = Settings() if args.live_llm else Settings(_env_file=None)
    live_provider = (
        settings.llm_primary_provider if settings.llm_primary_provider != "fake" else "ollama"
    )
    model_profile = (
        ModelProfile(
            provider=live_provider,
            model_id=settings.llm_primary_model_id,
            fallback_provider=settings.llm_fallback_provider,
            fallback_model_id=settings.llm_fallback_model_id,
        )
        if args.live_llm
        else ModelProfile(provider="fake", model_id="scripted-demo-v1")
    )
    agent_configs: list[AgentConfig] = build_default_agent_configs(
        args.agents,
        model_profile=model_profile,
    )

    if args.live_llm:
        runtime = BoundedAgentRuntime(navigation=nav, settings=settings)
        judge_model = None
    else:
        from tests.integration.test_m1_m2_m3_langgraph_integration import (
            DynamicPhaseFakeChatModel,
        )

        scripted_models: dict[str, FakeChatModel] = {
            cfg.agent_id: DynamicPhaseFakeChatModel(agent_config=cfg)
            for cfg in agent_configs
        }
        team = AgentFactory(settings).create_team(agent_configs, primary_overrides=scripted_models)
        runtime = BoundedAgentRuntime(
            navigation=nav,
            settings=settings,
            provider_overrides={a.agent_id: a.provider_client for a in team.agents},
        )
        judge_model = FakeJudgeModel()
        _ = AIMessage  # keep consistent imports if extended

    debate_cfg = DebateConfig(
        session_id=args.session_id,
        attempt=1,
        environment_summary=env_summary,
        mission_constraints=constraints,
        agents=agent_configs,
        judge=JudgeConfig.from_preset(
            MissionPreset(args.judge_preset),
            model_profile=model_profile,
        ),
        budgets=ExecutionBudgets(max_rounds=args.max_rounds, require_rebuttal_round=True),
    )
    sink = RecordingEventSink()
    control = InProcessControlPort()

    result = await run_debate(
        debate_cfg,
        runtime,
        sink,
        control,
        judge_model=judge_model,
    )
    _print_result_summary(result, event_count=len(sink.events), events=sink.events)

    if args.output_json:
        out_path = Path(args.output_json)
        out_path.write_text(
            json.dumps(result.model_dump(mode="json", by_alias=True), indent=2),
            encoding="utf-8",
        )
        print(f"\nExported DebateResult JSON to {out_path}")

    return 0


async def _run_cli(args: argparse.Namespace) -> int:
    real_available = _has_real_member1_and_member3()

    if args.real_m1_m3:
        if not real_available:
            print(
                "ERROR: Member 1 (app.agents.runtime) or Member 3 (app.navigation.grid) "
                "not found; cannot run --real-m1-m3.",
                file=sys.stderr,
            )
            return 2
        return await _run_real_m1_m3(args)

    if not args.demo_fixtures:
        if real_available:
            return await _run_real_m1_m3(args)
        print(
            "ERROR: Member 1 (app.agents.runtime) and/or Member 3 (app.navigation.grid) are "
            "not available.\n"
            "Pass --demo-fixtures to run in explicitly labeled fixture demonstration mode.",
            file=sys.stderr,
        )
        return 2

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
    _print_result_summary(result, event_count=len(sink.events), events=sink.events)

    if args.compare_benchmarks:
        bench_cfg = BenchmarkConfig(
            benchmark_id="demo_bench_01",
            name="Standalone Demo Three-Arm Benchmark",
            scenarios=[
                BenchmarkScenario(
                    scenario_id="corridor_tradeoff",
                    name="Tradeoff Corridor",
                    environment_summary=config.environment_summary,
                    mission_constraints=config.mission_constraints,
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
        help="Run with explicitly labeled deterministic test fixtures",
    )
    parser.add_argument(
        "--real-m1-m3",
        action="store_true",
        help="Run end-to-end with real Member 1 BoundedAgentRuntime + Member 3 GridEnvironment",
    )
    parser.add_argument(
        "--live-llm",
        action="store_true",
        help="Use Groq/Gemini keys instead of scripted FakeChatModel in --real-m1-m3",
    )
    parser.add_argument(
        "--compare-benchmarks",
        action="store_true",
        help="Also run three-arm Mode A/B/C benchmark comparison (fixture mode)",
    )
    parser.add_argument(
        "--output-json", default=None, help="Optional path to write JSON DebateResult"
    )

    args = parser.parse_args()
    return asyncio.run(_run_cli(args))


if __name__ == "__main__":
    raise SystemExit(main())
