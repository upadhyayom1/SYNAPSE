"""Production composition of the existing agent, graph, judge, and navigation engines."""

from collections import Counter

from app.agents.objectives import is_planner_supported_by_navigation, validate_objective_params
from app.agents.provider import LLMProviderFactory, ProviderError
from app.agents.runtime import BoundedAgentRuntime
from app.api.errors import ApiError
from app.benchmarks.runner import run_benchmark
from app.judge.judge import LangChainJudgeModel
from app.orchestration.runner import resume_debate, run_debate
from app.orchestration.validation import validate_debate_config_runtime
from app.persistence.checkpoints import RedisCheckpointSaver
from app.schemas.benchmark import BenchmarkConfig
from app.schemas.common import DebatePhase, stable_digest
from app.schemas.events import DebateEvent, DebateEventType
from app.schemas.orchestration import DebateConfig
from app.services.navigation import GridConfig, freeze_navigation
from app.tools.navigation import _GeneratePathInput
from app.tools.registry import ToolRegistry


def configured_models(settings):
    models = [(settings.llm_primary_provider, settings.llm_primary_model_id)]
    if settings.llm_fallback_provider and settings.llm_fallback_model_id:
        models.append((settings.llm_fallback_provider, settings.llm_fallback_model_id))
    models.extend(
        [
            ("ollama", settings.ollama_model_id),
            ("groq", settings.groq_default_model_id),
            ("gemini", settings.gemini_default_model_id),
        ]
    )
    return [(provider, model) for provider, model in dict.fromkeys(models) if provider != "fake"]


def ready_provider(settings, provider):
    return {
        "ollama": settings.has_ollama_configured,
        "groq": settings.has_groq_credentials,
        "gemini": settings.has_gemini_credentials,
    }.get(provider, False)


async def probe_ollama_models(settings) -> tuple[bool, list[str]]:
    """Probe the configured Ollama endpoint briefly for connectivity and local model tags."""
    if not settings.has_ollama_configured or settings.llm_primary_provider == "fake":
        return False, []
    import httpx

    url = f"{settings.ollama_base_url}/api/tags"
    try:
        async with httpx.AsyncClient(timeout=0.5) as client:
            resp = await client.get(url)
        if resp.status_code != 200:
            return False, []
        data = resp.json()
        names = [
            str(item.get("name", "")).strip()
            for item in data.get("models", [])
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ]
        return True, list(dict.fromkeys(names))
    except Exception:
        return False, []


def _profile_model_allowed(provider: str | None, model_id: str | None, allowed, settings) -> bool:
    if (provider, model_id) in allowed:
        return True
    return bool(
        provider == "ollama"
        and settings.has_ollama_configured
        and isinstance(model_id, str)
        and model_id.strip()
    )


def validate_profile(profile, settings):
    allowed = configured_models(settings)
    fallback = (profile.fallback_provider, profile.fallback_model_id)
    if (
        not _profile_model_allowed(profile.provider, profile.model_id, allowed, settings)
        or (
            fallback != (None, None)
            and not _profile_model_allowed(fallback[0], fallback[1], allowed, settings)
        )
        or profile.timeout_s > settings.llm_request_timeout_s
        or profile.max_output_tokens > min(8192, settings.agent_max_tokens)
    ):
        raise ApiError(422, "MODEL_PROFILE_UNAVAILABLE", "Model profile is outside server limits.")


def validate_agent(agent, settings):
    validate_profile(agent.model_profile, settings)
    if not all(is_planner_supported_by_navigation(p) for p in agent.allowed_planners):
        raise ApiError(422, "PLANNER_UNAVAILABLE", "An agent planner is unavailable.")
    try:
        validate_objective_params(agent.objective, agent.objective_params)
    except ValueError as exc:
        raise ApiError(422, "INVALID_OBJECTIVE", str(exc)) from exc

    try:
        if any(type(value) not in (int, float) for value in agent.planner_params.values()):
            raise ValueError("Planner parameters must be numbers.")
        _GeneratePathInput(algorithm_params=agent.planner_params)
    except ValueError as exc:
        raise ApiError(422, "INVALID_PLANNER_PARAMS", "Planner parameters are invalid.") from exc


def validate_debate(config, settings):
    for agent in config.agents:
        validate_agent(agent, settings)
    validate_profile(config.judge.model_profile, settings)
    b = config.budgets
    if (
        not settings.min_agents <= len(config.agents) <= settings.max_agents
        or b.max_rounds > settings.max_rounds
        or b.max_duration_s > settings.job_timeout_s - 30
        or b.per_call_timeout_s > settings.llm_request_timeout_s
        or b.max_total_model_calls > 120
        or b.max_total_tool_calls > 240
        or (b.max_total_tokens or 0) > settings.agent_max_tokens * 8
        or b.max_refinement_attempts > 16
        or b.max_agent_refinements > 4
        or b.max_provider_retries > settings.llm_max_retries
        or b.max_concurrent_agents > settings.agent_max_concurrency
        or not b.require_rebuttal_round
    ):
        raise ApiError(422, "BUDGET_LIMIT", "Debate configuration exceeds server limits.")
    errors, _ = validate_debate_config_runtime(config)
    if errors:
        raise ApiError(422, "INVALID_DEBATE", "Debate configuration is invalid.", details=errors)


class ConfiguredJudge:
    def __init__(self, factory):
        self.factory = factory

    async def evaluate(self, *, system_prompt, user_prompt, model_profile, timeout_s):
        model = self.factory._build_chat_model(
            provider=model_profile.provider, model_id=model_profile.model_id, profile=model_profile
        )
        return await LangChainJudgeModel(model).evaluate(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model_profile=model_profile,
            timeout_s=timeout_s,
        )


class BenchmarkNavigation:
    def __init__(self, config, grids):
        self.ports = {}
        for scenario, grid in zip(config.scenarios, grids, strict=True):
            port = freeze_navigation(
                grid, scenario.environment_summary.environment_id, scenario.mission_constraints
            )
            for trial in range(len(scenario.seeds)):
                for mode in config.modes:
                    sid = (
                        f"bench_{config.benchmark_id}_{scenario.scenario_id}_t{trial}_{mode.value}"
                    )
                    self.ports[sid] = port

    async def get_environment_summary(self, session_id, environment_revision):
        return await self.ports[session_id].get_environment_summary(
            session_id, environment_revision
        )

    async def get_mission_constraints(self, session_id, environment_revision):
        return await self.ports[session_id].get_mission_constraints(
            session_id, environment_revision
        )

    async def generate(self, request):
        return await self.ports[request.session_id].generate(request)

    async def evaluate(self, request):
        return await self.ports[request.session_id].evaluate(request)


class PublishingToolRegistry(ToolRegistry):
    """Publish actual invocation and result using the runtime's server-bound context."""

    def __init__(self, sink):
        self.sink = sink
        self.invocations: Counter[str] = Counter()

    async def execute_tool_call(self, ctx, *, tool_name, raw_args, tool_call_id):
        index = self.invocations[ctx.operation_id]
        self.invocations[ctx.operation_id] += 1
        call_id = f"{ctx.operation_id}:{index}:{stable_digest(tool_call_id)}"[:128]
        # Keep structured public tool arguments in the canonical completion record.
        await self.emit(
            ctx,
            call_id,
            DebateEventType.TOOL_CALLED,
            {
                "toolCallId": call_id,
                "phase": ctx.phase.value,
                "toolName": tool_name if ctx.is_tool_permitted(tool_name) else "unavailable",
            },
        )
        text, record = await super().execute_tool_call(
            ctx, tool_name=tool_name, raw_args=raw_args, tool_call_id=call_id
        )
        # The proposal barrier already publishes the canonical completion for its tools.
        if ctx.phase != DebatePhase.PROPOSAL:
            await self.emit(
                ctx,
                call_id,
                DebateEventType.TOOL_COMPLETED,
                record.model_dump(mode="json", by_alias=True),
            )
        return text, record

    async def emit(self, ctx, call_id, kind, payload):
        try:
            await self.sink.publish(
                DebateEvent(
                    event_id=f"evt_{stable_digest(ctx.session_id, call_id, kind, length=32)}",
                    session_id=ctx.session_id,
                    attempt=1,
                    environment_revision=ctx.environment_revision,
                    round=ctx.round_number,
                    agent_id=ctx.agent_id,
                    type=kind,
                    payload=payload,
                )
            )
        except Exception:
            # The sink records trace degradation. Tool execution remains authoritative.
            return


class ProductionEngine:
    def __init__(self, settings):
        self.settings = settings
        self.factory = LLMProviderFactory(settings)
        self.judge = ConfiguredJudge(self.factory)

    def runtime(self, nav, sink, *, concurrency_limit: int | None = None):
        return BoundedAgentRuntime(
            navigation=nav,
            settings=self.settings,
            provider_factory=self.factory,
            tool_registry=PublishingToolRegistry(sink),
            concurrency_limit=concurrency_limit,
        )

    def check_profiles(self, agents, judge):
        for profile in [*(a.model_profile for a in agents), judge.model_profile]:
            if not ready_provider(self.settings, profile.provider):
                raise ProviderError(
                    code="PROVIDER_NOT_CONFIGURED",
                    message="A required provider is unavailable.",
                    provider=profile.provider,
                    model_id=profile.model_id,
                    retryable=False,
                )

    async def debate(self, document, sink, control, saver: RedisCheckpointSaver, *, resume):
        config = DebateConfig.model_validate(document["config"])
        self.check_profiles(config.agents, config.judge)
        grid = GridConfig.model_validate(document["grid"])
        nav = freeze_navigation(
            grid,
            config.environment_summary.environment_id,
            config.mission_constraints,
        )
        kwargs = {
            "config": config,
            "runtime": self.runtime(
                nav,
                sink,
                concurrency_limit=min(
                    config.budgets.max_concurrent_agents,
                    self.settings.agent_max_concurrency,
                ),
            ),
            "event_sink": sink,
            "control": control,
            "judge_model": self.judge,
            "navigation_port": nav,
            "checkpointer": saver,
            "thread_id": config.session_id,
        }
        return await (resume_debate(**kwargs) if resume else run_debate(**kwargs))

    async def benchmark(self, document, sink, control):
        config = BenchmarkConfig.model_validate(document["config"])
        for scenario in config.scenarios:
            agents = [*scenario.agents]
            if scenario.single_agent:
                agents.append(scenario.single_agent)
            self.check_profiles(agents, scenario.judge)
        nav = BenchmarkNavigation(config, [GridConfig.model_validate(g) for g in document["grids"]])
        return await run_benchmark(
            config,
            self.runtime(nav, sink),
            judge_model=self.judge,
            event_sink=sink,
            control=control,
            navigation_port=nav,
        )
