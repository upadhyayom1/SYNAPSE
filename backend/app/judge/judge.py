"""AI Judge evaluator, LangChain chat model adapter, bounded repair, and deterministic fallback."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from app.evaluation.ranking import EvaluationSummary
from app.judge.policy import build_deterministic_fallback_verdict, build_no_candidate_verdict
from app.judge.prompts import build_judge_prompts
from app.judge.validation import validate_judge_decision
from app.orchestration.ports import JudgeModelCallResult, JudgeModelPort
from app.schemas.agent import ModelProfile, UsageMetrics
from app.schemas.evidence import EvidenceRecord
from app.schemas.judge import (
    AlternativeSummary,
    JudgeDecisionOutcome,
    JudgeRawDecision,
    JudgeVerdict,
)
from app.schemas.navigation import PathResultAdapter
from app.schemas.orchestration import ChallengeRecord, DebateConfig, RecordedArgument


def _extract_usage(
    message: Any, *, model_profile: ModelProfile, elapsed_ms: float
) -> UsageMetrics:
    usage_meta = getattr(message, "usage_metadata", None)
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None

    if isinstance(usage_meta, dict):
        in_tok = usage_meta.get("input_tokens")
        out_tok = usage_meta.get("output_tokens")
        tot_tok = usage_meta.get("total_tokens")
        if isinstance(in_tok, int) and in_tok >= 0:
            input_tokens = in_tok
        if isinstance(out_tok, int) and out_tok >= 0:
            output_tokens = out_tok
        if isinstance(tot_tok, int) and tot_tok >= 0:
            total_tokens = tot_tok

    return UsageMetrics(
        model_calls=1,
        tool_calls=0,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
        latency_ms=elapsed_ms,
        actual_provider=model_profile.provider,
        actual_model_id=model_profile.model_id,
    )


def _merge_usage(left: UsageMetrics, right: UsageMetrics) -> UsageMetrics:
    tokens_avail = left.tokens_available or right.tokens_available

    def _add_opt(a: int | None, b: int | None) -> int | None:
        if a is None:
            return b
        if b is None:
            return a
        return a + b

    return UsageMetrics(
        model_calls=left.model_calls + right.model_calls,
        tool_calls=left.tool_calls + right.tool_calls,
        input_tokens=_add_opt(left.input_tokens, right.input_tokens) if tokens_avail else None,
        output_tokens=_add_opt(left.output_tokens, right.output_tokens) if tokens_avail else None,
        total_tokens=_add_opt(left.total_tokens, right.total_tokens) if tokens_avail else None,
        latency_ms=left.latency_ms + right.latency_ms,
        actual_provider=right.actual_provider or left.actual_provider,
        actual_model_id=right.actual_model_id or left.actual_model_id,
        fallback_used=left.fallback_used or right.fallback_used,
        fallback_reason=right.fallback_reason or left.fallback_reason,
        repair_attempts=left.repair_attempts + right.repair_attempts,
    )


class LangChainJudgeModel:
    """Adapter wrapping any LangChain BaseChatModel (e.g. from Member 1 provider factory)."""

    def __init__(self, chat_model: BaseChatModel) -> None:
        self._chat_model = chat_model

    async def evaluate(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model_profile: ModelProfile,
        timeout_s: float,
    ) -> JudgeModelCallResult:
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_prompt),
        ]
        started = time.perf_counter()
        raw_text: str | None = None
        is_ollama = self._chat_model.__class__.__name__ == "ChatOllama"
        if not is_ollama:
            try:
                structured_kwargs: dict[str, Any] = {"include_raw": True}
                if self._chat_model.__class__.__name__ == "ChatGroq":
                    if model_profile.model_id in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
                        structured_kwargs.update(method="json_schema", strict=True)
                    else:
                        structured_kwargs["method"] = "json_mode"
                structured_runnable = self._chat_model.with_structured_output(
                    JudgeRawDecision,
                    **structured_kwargs,
                )
                response = await asyncio.wait_for(
                    structured_runnable.ainvoke(messages),
                    timeout=timeout_s,
                )
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                if isinstance(response, dict) and "parsed" in response:
                    raw_msg = response.get("raw")
                    parsed = response.get("parsed")
                    usage = _extract_usage(
                        raw_msg, model_profile=model_profile, elapsed_ms=elapsed_ms
                    )
                    if raw_msg is not None and hasattr(raw_msg, "content"):
                        raw_text = str(raw_msg.content)
                    if isinstance(parsed, JudgeRawDecision):
                        return JudgeModelCallResult(decision=parsed, usage=usage, raw_text=raw_text)
                    if isinstance(parsed, dict):
                        return JudgeModelCallResult(
                            decision=JudgeRawDecision.model_validate(parsed),
                            usage=usage,
                            raw_text=raw_text,
                        )
                    return JudgeModelCallResult(
                        decision=None,
                        usage=usage,
                        failed_model_calls=1,
                        raw_text=raw_text,
                        error="The judge response did not match the decision schema.",
                    )
                if isinstance(response, JudgeRawDecision):
                    return JudgeModelCallResult(
                        decision=response,
                        usage=UsageMetrics(
                            model_calls=1,
                            latency_ms=elapsed_ms,
                            actual_provider=model_profile.provider,
                            actual_model_id=model_profile.model_id,
                        ),
                    )
            except NotImplementedError:
                pass
            except TimeoutError:
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                return JudgeModelCallResult(
                    decision=None,
                    usage=UsageMetrics(
                        model_calls=1,
                        latency_ms=elapsed_ms,
                        actual_provider=model_profile.provider,
                        actual_model_id=model_profile.model_id,
                    ),
                    failed_model_calls=1,
                    error=f"Judge model timed out after {timeout_s:.1f}s.",
                )
            except Exception as exc:
                from app.agents.provider import classify_provider_error

                error = classify_provider_error(
                    exc, provider=model_profile.provider, model_id=model_profile.model_id
                )
                status = error.status_code
                reason = f"HTTP {status}" if status is not None else error.code
                retry_after_s = None
                if error.code == "PROVIDER_RATE_LIMIT":
                    retry_after_s = (
                        10.0 if error.retry_after_s is None else error.retry_after_s + 0.5
                    )
                return JudgeModelCallResult(
                    decision=None,
                    usage=_extract_usage(
                        None,
                        model_profile=model_profile,
                        elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    ),
                    failed_model_calls=1,
                    error=f"Judge provider request failed ({reason}).",
                    retry_after_s=retry_after_s,
                )

        # Direct JSON invocation (primary path for local Ollama MLX runner and fallback otherwise)
        try:
            raw_msg = await asyncio.wait_for(
                self._chat_model.ainvoke(messages),
                timeout=timeout_s,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            usage = _extract_usage(raw_msg, model_profile=model_profile, elapsed_ms=elapsed_ms)
            raw_text = str(getattr(raw_msg, "content", ""))
            cleaned = raw_text.strip()
            if cleaned.startswith("```"):
                lines = cleaned.splitlines()
                cleaned = "\n".join(
                    line for line in lines if not line.strip().startswith("```")
                ).strip()
            if not cleaned.startswith("{"):
                start_idx = cleaned.find("{")
                end_idx = cleaned.rfind("}")
                if start_idx != -1 and end_idx > start_idx:
                    cleaned = cleaned[start_idx : end_idx + 1]
            parsed_json = json.loads(cleaned)
            decision = JudgeRawDecision.model_validate(parsed_json)
            return JudgeModelCallResult(decision=decision, usage=usage, raw_text=raw_text)
        except TimeoutError:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return JudgeModelCallResult(
                decision=None,
                usage=UsageMetrics(
                    model_calls=1,
                    latency_ms=elapsed_ms,
                    actual_provider=model_profile.provider,
                    actual_model_id=model_profile.model_id,
                ),
                failed_model_calls=1,
                error=f"Judge model timed out after {timeout_s:.1f}s.",
            )
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return JudgeModelCallResult(
                decision=None,
                usage=UsageMetrics(
                    model_calls=1,
                    latency_ms=elapsed_ms,
                    actual_provider=model_profile.provider,
                    actual_model_id=model_profile.model_id,
                ),
                failed_model_calls=1,
                raw_text=raw_text,
                error=f"Judge model invocation failed ({type(exc).__name__}): {exc}",
            )


class JudgeEvaluator:
    """Coordinates AI Judge invocation, programmatic validation, bounded repair, and fallback."""

    def __init__(self, model_port: JudgeModelPort | None = None) -> None:
        self._model_port = model_port

    async def decide(
        self,
        *,
        config: DebateConfig,
        summary: EvaluationSummary,
        candidates: dict[str, PathResultAdapter],
        evidence_store: dict[str, EvidenceRecord],
        messages: list[RecordedArgument],
        challenges: list[ChallengeRecord],
        remaining_judge_budget: int,
        timeout_s: float,
    ) -> JudgeVerdict:
        """Produce a validated JudgeVerdict or an explicit deterministic fallback."""
        env_rev = config.environment_summary.environment_revision
        if not summary.ranked_candidates:
            return build_no_candidate_verdict(
                summary,
                config.judge,
                environment_revision=env_rev,
            )

        debate_influenced = any(
            candidates[item.candidate_id].parent_candidate_id is not None
            for item in summary.ranked_candidates[:1]
        )

        if self._model_port is None:
            return build_deterministic_fallback_verdict(
                summary,
                candidates,
                config.judge,
                environment_revision=env_rev,
                fallback_reason="No AI judge model adapter configured.",
                debate_influenced=debate_influenced,
            )

        if remaining_judge_budget < 1:
            return build_deterministic_fallback_verdict(
                summary,
                candidates,
                config.judge,
                environment_revision=env_rev,
                fallback_reason="Judge call budget exhausted prior to evaluation.",
                debate_influenced=debate_influenced,
            )

        cumulative_usage = UsageMetrics()
        validation_errors: list[str] = []
        repair_attempted = False
        max_attempts = min(2, config.judge.max_judge_calls, remaining_judge_budget)

        deadline = time.monotonic() + timeout_s
        profile = config.judge.model_profile
        fallback_reason: str | None = None
        for attempt_idx in range(max_attempts):
            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                validation_errors.append("Judge time budget exhausted.")
                break
            is_repair = attempt_idx > 0
            if is_repair:
                repair_attempted = True

            sys_prompt, user_prompt = build_judge_prompts(
                config=config,
                summary=summary,
                candidates=candidates,
                evidence_store=evidence_store,
                messages=messages,
                challenges=challenges,
                repair_errors=validation_errors if is_repair else None,
            )

            try:
                call_res = await self._model_port.evaluate(
                    system_prompt=sys_prompt,
                    user_prompt=user_prompt,
                    model_profile=profile,
                    timeout_s=min(remaining_s, profile.timeout_s),
                )
            except Exception as exc:
                cumulative_usage = _merge_usage(
                    cumulative_usage,
                    UsageMetrics(
                        model_calls=1,
                        actual_provider=config.judge.model_profile.provider,
                        actual_model_id=config.judge.model_profile.model_id,
                        repair_attempts=1 if is_repair else 0,
                    ),
                )
                return build_deterministic_fallback_verdict(
                    summary,
                    candidates,
                    config.judge,
                    environment_revision=env_rev,
                    fallback_reason=f"Judge model request failed ({type(exc).__name__}).",
                    validation_errors=validation_errors,
                    repair_attempted=repair_attempted,
                    usage=cumulative_usage,
                    debate_influenced=debate_influenced,
                )

            cumulative_usage = _merge_usage(cumulative_usage, call_res.usage)
            if fallback_reason:
                cumulative_usage = cumulative_usage.model_copy(update={
                    "fallback_used": True, "fallback_reason": fallback_reason,
                })
            if is_repair:
                cumulative_usage = cumulative_usage.model_copy(
                    update={"repair_attempts": max(cumulative_usage.repair_attempts, attempt_idx)}
                )

            if call_res.decision is None:
                err_msg = call_res.error or "Judge model returned no structured decision."
                validation_errors = [err_msg]
                delay = call_res.retry_after_s
                if delay is not None and attempt_idx + 1 < max_attempts:
                    if profile.fallback_provider and profile.fallback_model_id:
                        fallback_reason = err_msg
                        profile = profile.model_copy(update={
                            "provider": profile.fallback_provider,
                            "model_id": profile.fallback_model_id,
                            "fallback_provider": None,
                            "fallback_model_id": None,
                        })
                    elif delay < deadline - time.monotonic():
                        await asyncio.sleep(delay)
                    else:
                        break
                continue

            validation_errors = validate_judge_decision(
                call_res.decision,
                ranked_candidates=summary.ranked_candidates,
                candidates=candidates,
                evidence_store=evidence_store,
                judge_config=config.judge,
                expected_revision=env_rev,
            )

            if not validation_errors:
                raw = call_res.decision
                rejected_alts = list(raw.rejected_alternatives)
                existing_alt_ids = {a.candidate_id for a in rejected_alts}
                for ex in summary.excluded_candidates:
                    if ex.candidate_id not in existing_alt_ids:
                        rejected_alts.append(
                            AlternativeSummary(
                                candidate_id=ex.candidate_id,
                                reason="Excluded: " + "; ".join(r.message for r in ex.reasons),
                            )
                        )
                return JudgeVerdict(
                    outcome=JudgeDecisionOutcome.SELECTED,
                    selected_candidate_id=raw.selected_candidate_id,
                    ranked_candidates=summary.ranked_candidates,
                    excluded_candidates=summary.excluded_candidates,
                    rationale=raw.rationale,
                    constraint_satisfaction_summary=raw.constraint_satisfaction_summary,
                    key_trade_offs=raw.key_trade_offs,
                    rejected_alternatives=rejected_alts,
                    evidence_ids=raw.cited_evidence_ids,
                    debate_influenced_outcome=raw.debate_influenced_outcome or debate_influenced,
                    debate_influence_summary=raw.debate_influence_summary,
                    criteria_version=config.judge.criteria_version,
                    weights=config.judge.weights.as_dict(),
                    normalized_weights=config.judge.weights.normalized(),
                    anchors=config.judge.anchors,
                    score_tolerance=config.judge.score_tolerance,
                    tie_break_policy=config.judge.tie_break_policy,
                    environment_revision=env_rev,
                    fallback_used=False,
                    degraded_ai_judgment=False,
                    fallback_reason=None,
                    selection_policy_used=(
                        "ai_judge_override_within_tolerance"
                        if raw.selected_candidate_id != summary.ranked_candidates[0].candidate_id
                        else "ai_judge_validated"
                    ),
                    validation_errors=[],
                    repair_attempted=repair_attempted,
                    judge_usage=cumulative_usage,
                )

        return build_deterministic_fallback_verdict(
            summary,
            candidates,
            config.judge,
            environment_revision=env_rev,
            fallback_reason=(
                "AI judge could not return a validated decision: " + "; ".join(validation_errors)
            ),
            validation_errors=validation_errors,
            repair_attempted=repair_attempted,
            usage=cumulative_usage,
            debate_influenced=debate_influenced,
        )
