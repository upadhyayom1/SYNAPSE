"""Injectable LLM provider adapter, retry/fallback wrapper, and deterministic fake model."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langchain_core.exceptions import OutputParserException
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field, PrivateAttr, ValidationError

from app.core.config import Settings
from app.schemas.agent import ModelProfile

logger = logging.getLogger(__name__)

_SECRET_PATTERN = re.compile(
    r"(gsk_[A-Za-z0-9_\-]+|AIza[A-Za-z0-9_\-]+|Bearer\s+[A-Za-z0-9._\-]+|api[_-]?key=\S+)",
    re.IGNORECASE,
)


def sanitize_error_text(raw: str) -> str:
    """Strip potential API keys or bearer tokens from provider error messages."""
    cleaned = _SECRET_PATTERN.sub("[REDACTED]", raw)
    return cleaned[:400]


_RETRY_AFTER_TEXT_RE = re.compile(
    r"try again in\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s)\b",
    re.IGNORECASE,
)


class ProviderError(Exception):
    """Sanitized, classified error raised by LLMProviderClient."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        provider: str,
        model_id: str,
        retryable: bool = False,
        is_auth_error: bool = False,
        status_code: int | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        safe_msg = sanitize_error_text(message)
        super().__init__(safe_msg)
        self.code = code
        self.message = safe_msg
        self.provider = provider
        self.model_id = model_id
        self.retryable = retryable
        self.is_auth_error = is_auth_error
        self.status_code = status_code
        self.retry_after_s = retry_after_s


class StructuredOutputParseError(Exception):
    """Raised when structured output could not be parsed into the target Pydantic schema."""

    def __init__(self, message: str, *, raw_text: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.raw_text = raw_text


@dataclass(slots=True)
class ModelInvocationResult:
    """Result and telemetry captured from a single logical provider invocation."""

    message: AIMessage | None = None
    structured_output: BaseModel | None = None
    raw_text: str = ""
    provider: str = ""
    model_id: str = ""
    fallback_used: bool = False
    fallback_reason: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    latency_ms: float = 0.0
    attempts: int = 1


def _extract_status_code(exc: BaseException) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    resp_status = getattr(response, "status_code", None)
    if isinstance(resp_status, int):
        return resp_status
    return None


def _extract_retry_after_s(exc: BaseException, raw_msg: str) -> float | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None and hasattr(headers, "get"):
        header_val = headers.get("retry-after") or headers.get("Retry-After")
        if header_val is not None:
            try:
                parsed = float(str(header_val).strip())
                return max(0.0, min(30.0, parsed))
            except ValueError:
                pass
    match = _RETRY_AFTER_TEXT_RE.search(raw_msg)
    if match:
        value = float(match.group(1))
        if match.group(2).lower() == "ms":
            value /= 1000.0
        return max(0.5, min(30.0, value))
    return None


def classify_provider_error(
    exc: BaseException,
    *,
    provider: str,
    model_id: str,
) -> ProviderError:
    """Map raw SDK/network/timeout exceptions into a safe classified ProviderError."""
    if isinstance(exc, ProviderError):
        return exc

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return ProviderError(
            code="PROVIDER_TIMEOUT",
            message=f"{provider} request timed out for model {model_id}.",
            provider=provider,
            model_id=model_id,
            retryable=True,
        )

    status_code = _extract_status_code(exc)
    exc_name = type(exc).__name__.lower()
    raw_msg = sanitize_error_text(str(exc) or type(exc).__name__)

    if (
        status_code in (401, 403)
        or "authentication" in exc_name
        or "permission" in exc_name
        or "unauthorized" in raw_msg.lower()
        or "invalid api key" in raw_msg.lower()
    ):
        return ProviderError(
            code="PROVIDER_AUTH_ERROR",
            message=f"Authentication failed for provider '{provider}'.",
            provider=provider,
            model_id=model_id,
            retryable=False,
            is_auth_error=True,
            status_code=status_code,
        )

    if status_code == 429 or "ratelimit" in exc_name or "rate limit" in raw_msg.lower():
        return ProviderError(
            code="PROVIDER_RATE_LIMIT",
            message=f"Rate limit encountered for '{provider}' ({model_id}).",
            provider=provider,
            model_id=model_id,
            retryable=True,
            status_code=status_code,
            retry_after_s=_extract_retry_after_s(exc, raw_msg),
        )

    if status_code in (400, 404, 422) or "badrequest" in exc_name:
        is_tool_use_glitch = status_code == 400 and "tool_use_failed" in raw_msg.lower()
        return ProviderError(
            code="PROVIDER_TOOL_USE_FAILED" if is_tool_use_glitch else "PROVIDER_BAD_REQUEST",
            message=f"Provider '{provider}' rejected request: {raw_msg}",
            provider=provider,
            model_id=model_id,
            retryable=is_tool_use_glitch,
            status_code=status_code,
        )

    if status_code == 501:
        return ProviderError(
            code="PROVIDER_UNSUPPORTED_FEATURE",
            message=f"Provider '{provider}' does not support requested mode: {raw_msg}",
            provider=provider,
            model_id=model_id,
            retryable=False,
            status_code=status_code,
        )

    if (
        (status_code is not None and status_code >= 500)
        or "connect" in exc_name
        or "timeout" in exc_name
        or "unavailable" in exc_name
        or isinstance(exc, OSError)
    ):
        return ProviderError(
            code="PROVIDER_UNAVAILABLE",
            message=f"Transient provider failure on '{provider}': {raw_msg}",
            provider=provider,
            model_id=model_id,
            retryable=True,
            status_code=status_code,
        )

    return ProviderError(
        code="PROVIDER_ERROR",
        message=f"Provider '{provider}' failed: {raw_msg}",
        provider=provider,
        model_id=model_id,
        retryable=False,
        status_code=status_code,
    )


def extract_token_usage(message: AIMessage | None) -> tuple[int | None, int | None, int | None]:
    """Extract token counts from LangChain AIMessage metadata when reported."""
    if message is None:
        return None, None, None

    usage = getattr(message, "usage_metadata", None)
    if isinstance(usage, dict):
        inp = usage.get("input_tokens")
        out = usage.get("output_tokens")
        tot = usage.get("total_tokens")
        if inp is not None or out is not None or tot is not None:
            computed_total = (
                tot if tot is not None else ((inp or 0) + (out or 0))
            )
            return inp, out, computed_total

    resp_meta = getattr(message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(token_usage, dict):
            inp = token_usage.get("prompt_tokens") or token_usage.get("input_tokens")
            out = token_usage.get("completion_tokens") or token_usage.get("output_tokens")
            tot = token_usage.get("total_tokens")
            if inp is not None or out is not None or tot is not None:
                return inp, out, tot

    return None, None, None


def _coerce_raw_text(message: AIMessage | None) -> str:
    if message is None:
        return ""
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def parse_json_into_schema[TModel: BaseModel](raw_text: str, schema: type[TModel]) -> TModel:
    """Extract JSON from raw model text (including fenced code blocks) and validate."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            text = "\n".join(lines[1:-1]).strip()

    try:
        return schema.model_validate_json(text)
    except ValidationError:
        pass

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        snippet = text[start : end + 1]
        try:
            payload = json.loads(snippet)
            return schema.model_validate(payload)
        except (json.JSONDecodeError, ValidationError) as exc:
            raise StructuredOutputParseError(
                f"Failed to parse structured output for {schema.__name__}: {exc}",
                raw_text=raw_text,
            ) from exc

    raise StructuredOutputParseError(
        f"No valid JSON object found for {schema.__name__}.",
        raw_text=raw_text,
    )


FakeScriptItem = (
    AIMessage
    | BaseModel
    | dict[str, Any]
    | str
    | BaseException
    | Callable[[list[BaseMessage], list[str]], Any]
)


@dataclass
class RecordedModelCall:
    """Inspection record captured by FakeChatModel for deterministic test assertions."""

    messages: list[BaseMessage]
    bound_tool_names: list[str] = field(default_factory=list)
    structured_schema: str | None = None


class _FakeBoundRunnable(Runnable[Any, Any]):
    """Lightweight runnable returned by FakeChatModel.bind_tools / with_structured_output."""

    def __init__(
        self,
        parent: FakeChatModel,
        *,
        bound_tool_names: list[str] | None = None,
        structured_schema: type[BaseModel] | None = None,
    ) -> None:
        self._parent = parent
        self._bound_tool_names = bound_tool_names or []
        self._structured_schema = structured_schema

    def invoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        messages = list(input) if isinstance(input, Sequence) else [input]
        return self._parent._resolve_sync(
            messages,
            bound_tool_names=self._bound_tool_names,
            structured_schema=self._structured_schema,
        )

    async def ainvoke(self, input: Any, config: Any = None, **kwargs: Any) -> Any:
        messages = list(input) if isinstance(input, Sequence) else [input]
        return await self._parent._resolve_async(
            messages,
            bound_tool_names=self._bound_tool_names,
            structured_schema=self._structured_schema,
        )


class FakeChatModel(BaseChatModel):
    """Deterministic scripted LangChain chat model for unit and integration tests."""

    model_name: str = "fake-chat-model"
    responses: list[Any] = Field(default_factory=list)
    delay_s: float = 0.0
    _cursor: int = PrivateAttr(default=0)
    _calls: list[RecordedModelCall] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "fake-chat-model"

    @property
    def recorded_calls(self) -> list[RecordedModelCall]:
        """Return all recorded invocations made against this fake model."""
        return list(self._calls)

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        names: list[str] = []
        for tool in tools:
            if isinstance(tool, BaseTool):
                names.append(tool.name)
            elif isinstance(tool, dict):
                names.append(str(tool.get("name") or tool.get("function", {}).get("name", "")))
            else:
                names.append(getattr(tool, "__name__", str(tool)))
        return _FakeBoundRunnable(self, bound_tool_names=names)

    def with_structured_output(
        self,
        schema: type[BaseModel] | dict[str, Any],
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        if isinstance(schema, type) and issubclass(schema, BaseModel):
            return _FakeBoundRunnable(self, structured_schema=schema)
        return _FakeBoundRunnable(self)

    def _next_item(self) -> Any:
        if self._cursor >= len(self.responses):
            raise RuntimeError("FakeChatModel exhausted scripted responses.")
        item = self.responses[self._cursor]
        self._cursor += 1
        return item

    def _coerce_response(
        self,
        item: Any,
        messages: list[BaseMessage],
        bound_tool_names: list[str],
        structured_schema: type[BaseModel] | None,
    ) -> Any:
        if callable(item) and not isinstance(item, BaseModel):
            item = item(messages, bound_tool_names)
        if isinstance(item, BaseException):
            raise item

        if structured_schema is not None:
            if isinstance(item, structured_schema):
                return item
            if isinstance(item, dict):
                return structured_schema.model_validate(item)
            if isinstance(item, AIMessage):
                return parse_json_into_schema(_coerce_raw_text(item), structured_schema)
            if isinstance(item, str):
                return parse_json_into_schema(item, structured_schema)
            raise StructuredOutputParseError(
                f"Fake response {type(item).__name__} cannot validate "
                f"as {structured_schema.__name__}"
            )

        if isinstance(item, AIMessage):
            return item
        if isinstance(item, BaseModel):
            return AIMessage(content=item.model_dump_json(by_alias=True))
        if isinstance(item, dict):
            return AIMessage(content=json.dumps(item))
        return AIMessage(content=str(item))

    def _resolve_sync(
        self,
        messages: list[BaseMessage],
        *,
        bound_tool_names: list[str],
        structured_schema: type[BaseModel] | None,
    ) -> Any:
        self._calls.append(
            RecordedModelCall(
                messages=list(messages),
                bound_tool_names=list(bound_tool_names),
                structured_schema=structured_schema.__name__ if structured_schema else None,
            )
        )
        item = self._next_item()
        return self._coerce_response(item, messages, bound_tool_names, structured_schema)

    async def _resolve_async(
        self,
        messages: list[BaseMessage],
        *,
        bound_tool_names: list[str],
        structured_schema: type[BaseModel] | None,
    ) -> Any:
        if self.delay_s > 0:
            await asyncio.sleep(self.delay_s)
        return self._resolve_sync(
            messages,
            bound_tool_names=bound_tool_names,
            structured_schema=structured_schema,
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = self._resolve_sync(messages, bound_tool_names=[], structured_schema=None)
        if not isinstance(msg, AIMessage):
            msg = AIMessage(content=str(msg))
        return ChatResult(generations=[ChatGeneration(message=msg)])

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        msg = await self._resolve_async(messages, bound_tool_names=[], structured_schema=None)
        if not isinstance(msg, AIMessage):
            msg = AIMessage(content=str(msg))
        return ChatResult(generations=[ChatGeneration(message=msg)])


class LLMProviderClient:
    """Async provider adapter with bounded retries, jittered backoff, and optional fallback."""

    def __init__(
        self,
        *,
        primary_model: BaseChatModel,
        primary_provider: str,
        primary_model_id: str,
        fallback_model: BaseChatModel | None = None,
        fallback_provider: str | None = None,
        fallback_model_id: str | None = None,
        timeout_s: float = 30.0,
        max_retries: int = 2,
        base_backoff_s: float = 0.25,
    ) -> None:
        self._primary_model = primary_model
        self._primary_provider = primary_provider
        self._primary_model_id = primary_model_id
        self._fallback_model = fallback_model
        self._fallback_provider = fallback_provider
        self._fallback_model_id = fallback_model_id
        self._timeout_s = timeout_s
        self._max_retries = max_retries
        self._base_backoff_s = base_backoff_s

    @property
    def supports_strict_groq_output(self) -> bool:
        return (
            self._primary_model.__class__.__name__ == "ChatGroq"
            and self._primary_model_id in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}
        )

    def _effective_timeout(self, timeout_s: float | None, deadline_utc: datetime | None) -> float:
        chosen = timeout_s if timeout_s is not None else self._timeout_s
        if deadline_utc is None:
            return chosen
        remaining = (deadline_utc - datetime.now(UTC)).total_seconds()
        if remaining <= 0:
            raise ProviderError(
                code="DEADLINE_EXCEEDED",
                message="Agent execution deadline exceeded before provider call.",
                provider=self._primary_provider,
                model_id=self._primary_model_id,
                retryable=False,
            )
        return min(chosen, remaining)

    async def _invoke_with_retries(
        self,
        *,
        model: BaseChatModel,
        provider: str,
        model_id: str,
        call_fn: Callable[[BaseChatModel], Any],
        timeout_s: float | None,
        deadline_utc: datetime | None,
    ) -> tuple[Any, int]:
        attempts = 0
        last_error: ProviderError | None = None

        while attempts <= self._max_retries:
            attempts += 1
            effective_timeout = self._effective_timeout(timeout_s, deadline_utc)
            try:
                response = await asyncio.wait_for(call_fn(model), timeout=effective_timeout)
                return response, attempts
            except asyncio.CancelledError:
                raise
            except StructuredOutputParseError:
                raise
            except OutputParserException as exc:
                cause = exc.__cause__
                fields = (
                    ", ".join(
                        ".".join(map(str, error["loc"])) + " (" + error["type"] + ")"
                        for error in cause.errors()[:8]
                    )
                    if isinstance(cause, ValidationError)
                    else ""
                )
                detail = f": {fields}" if fields else ""
                raise StructuredOutputParseError(
                    f"Invalid structured model response{detail}"
                ) from exc
            except Exception as exc:
                classified = classify_provider_error(exc, provider=provider, model_id=model_id)
                last_error = classified
                if classified.is_auth_error or not classified.retryable:
                    raise classified from exc
                if attempts > self._max_retries:
                    break
                delay = self._base_backoff_s * (2 ** (attempts - 1))
                if classified.code == "PROVIDER_RATE_LIMIT":
                    if self._base_backoff_s >= 0.1:
                        hint = classified.retry_after_s
                        target = (hint + 0.5) if hint is not None else min(16.0, 4.0 * attempts)
                        delay = max(delay, min(25.0, target))
                    else:
                        delay = max(delay, min(0.05, self._base_backoff_s * 4 * attempts))
                jitter = random.uniform(0.0, delay * 0.25)
                sleep_for = delay + jitter
                if deadline_utc is not None:
                    remaining = (deadline_utc - datetime.now(UTC)).total_seconds()
                    if remaining <= sleep_for:
                        raise classified from exc
                await asyncio.sleep(sleep_for)

        assert last_error is not None
        raise last_error

    async def _run_with_fallback(
        self,
        *,
        call_fn: Callable[[BaseChatModel], Any],
        timeout_s: float | None,
        deadline_utc: datetime | None,
    ) -> tuple[Any, str, str, bool, str | None, int, float]:
        started = time.perf_counter()
        try:
            res, attempts = await self._invoke_with_retries(
                model=self._primary_model,
                provider=self._primary_provider,
                model_id=self._primary_model_id,
                call_fn=call_fn,
                timeout_s=timeout_s,
                deadline_utc=deadline_utc,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return (
                res,
                self._primary_provider,
                self._primary_model_id,
                False,
                None,
                attempts,
                elapsed_ms,
            )
        except ProviderError as primary_err:
            can_fallback = (
                self._fallback_model is not None
                and self._fallback_provider is not None
                and self._fallback_model_id is not None
                and primary_err.retryable
                and not primary_err.is_auth_error
            )
            if not can_fallback:
                raise

            logger.warning(
                "Primary provider '%s' failed (%s); falling back to '%s'.",
                self._primary_provider,
                primary_err.code,
                self._fallback_provider,
            )
            assert self._fallback_model is not None
            assert self._fallback_provider is not None
            assert self._fallback_model_id is not None

            res, fb_attempts = await self._invoke_with_retries(
                model=self._fallback_model,
                provider=self._fallback_provider,
                model_id=self._fallback_model_id,
                call_fn=call_fn,
                timeout_s=timeout_s,
                deadline_utc=deadline_utc,
            )
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            return (
                res,
                self._fallback_provider,
                self._fallback_model_id,
                True,
                f"{primary_err.code}: {primary_err.message}",
                fb_attempts,
                elapsed_ms,
            )

    async def ainvoke_chat(
        self,
        messages: Sequence[BaseMessage],
        *,
        tools: Sequence[BaseTool] | None = None,
        timeout_s: float | None = None,
        deadline_utc: datetime | None = None,
    ) -> ModelInvocationResult:
        """Invoke chat model asynchronously with optional tool binding."""
        msg_list = list(messages)

        def _call(model: BaseChatModel) -> Any:
            runnable: Runnable[Any, Any] = model.bind_tools(list(tools)) if tools else model
            return runnable.ainvoke(msg_list)

        res, prov, mod, fb_used, fb_reason, attempts, latency_ms = await self._run_with_fallback(
            call_fn=_call,
            timeout_s=timeout_s,
            deadline_utc=deadline_utc,
        )
        ai_msg = res if isinstance(res, AIMessage) else AIMessage(content=str(res))
        inp, out, tot = extract_token_usage(ai_msg)
        return ModelInvocationResult(
            message=ai_msg,
            raw_text=_coerce_raw_text(ai_msg),
            provider=prov,
            model_id=mod,
            fallback_used=fb_used,
            fallback_reason=fb_reason,
            input_tokens=inp,
            output_tokens=out,
            total_tokens=tot,
            latency_ms=latency_ms,
            attempts=attempts,
        )

    async def ainvoke_structured[TModel: BaseModel](
        self,
        messages: Sequence[BaseMessage],
        schema: type[TModel],
        *,
        timeout_s: float | None = None,
        deadline_utc: datetime | None = None,
    ) -> ModelInvocationResult:
        """Invoke model separately for structured Pydantic output without bound tools."""
        msg_list = list(messages)

        def _call(model: BaseChatModel) -> Any:
            model_cls = model.__class__.__name__
            if model_cls == "ChatOllama":
                # Ollama MLX runner (e.g. gemma4:12b-mlx) rejects `format` structured output
                # with HTTP 501, and tool-mode structured output after ToolMessages returns
                # text; invoke directly and parse JSON via parse_json_into_schema below.
                call_msgs = list(msg_list)
                last_txt = str(getattr(call_msgs[-1], "content", "") if call_msgs else "")
                if "json" not in last_txt.lower():
                    from langchain_core.messages import HumanMessage

                    keys_hint = json.dumps(list(schema.model_fields.keys()))
                    call_msgs.append(
                        HumanMessage(
                            content=(
                                f"Respond ONLY with a single valid JSON object matching "
                                f"{schema.__name__} with keys {keys_hint}."
                            )
                        )
                    )
                return model.ainvoke(call_msgs)
            if model_cls == "ChatGroq":
                if model.model_name in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
                    runnable = model.with_structured_output(
                        schema, method="json_schema", strict=True
                    )
                else:
                    runnable = model.with_structured_output(schema, method="json_mode")
            else:
                runnable = model.with_structured_output(schema)
            return runnable.ainvoke(msg_list)

        res, prov, mod, fb_used, fb_reason, attempts, latency_ms = await self._run_with_fallback(
            call_fn=_call,
            timeout_s=timeout_s,
            deadline_utc=deadline_utc,
        )

        parsed: TModel
        raw_text = ""
        ai_msg: AIMessage | None = None

        if isinstance(res, schema):
            parsed = res
            raw_text = res.model_dump_json(by_alias=True)
        elif isinstance(res, dict):
            parsed = schema.model_validate(res)
            raw_text = parsed.model_dump_json(by_alias=True)
        elif isinstance(res, AIMessage):
            ai_msg = res
            raw_text = _coerce_raw_text(res)
            parsed = parse_json_into_schema(raw_text, schema)
        else:
            raw_text = str(res)
            parsed = parse_json_into_schema(raw_text, schema)

        inp, out, tot = extract_token_usage(ai_msg)
        return ModelInvocationResult(
            message=ai_msg,
            structured_output=parsed,
            raw_text=raw_text,
            provider=prov,
            model_id=mod,
            fallback_used=fb_used,
            fallback_reason=fb_reason,
            input_tokens=inp,
            output_tokens=out,
            total_tokens=tot,
            latency_ms=latency_ms,
            attempts=attempts,
        )


class LLMProviderFactory:
    """Factory creating configured LLMProviderClient instances from Settings and ModelProfile."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _build_chat_model(
        self,
        *,
        provider: str,
        model_id: str,
        profile: ModelProfile,
    ) -> BaseChatModel:
        if provider == "fake":
            return FakeChatModel(model_name=model_id)

        if provider == "ollama":
            if not self._settings.has_ollama_configured:
                raise ProviderError(
                    code="PROVIDER_NOT_CONFIGURED",
                    message="OLLAMA_BASE_URL is not configured.",
                    provider="ollama",
                    model_id=model_id,
                    retryable=False,
                )
            from langchain_ollama import ChatOllama

            ollama_kwargs: dict[str, Any] = {
                "model": model_id,
                "base_url": self._settings.ollama_base_url,
                "temperature": profile.temperature,
                "num_predict": profile.max_output_tokens,
                "reasoning": False,
                "async_client_kwargs": {"timeout": profile.timeout_s},
                "sync_client_kwargs": {"timeout": profile.timeout_s},
            }
            if profile.seed is not None:
                ollama_kwargs["seed"] = profile.seed
            return ChatOllama(**ollama_kwargs)

        if provider == "groq":
            if not self._settings.has_groq_credentials:
                raise ProviderError(
                    code="PROVIDER_NOT_CONFIGURED",
                    message="GROQ_API_KEY is not configured.",
                    provider="groq",
                    model_id=model_id,
                    retryable=False,
                    is_auth_error=True,
                )
            from langchain_groq import ChatGroq

            assert self._settings.groq_api_key is not None
            kwargs: dict[str, Any] = {
                "model": model_id,
                "groq_api_key": self._settings.groq_api_key,
                "temperature": profile.temperature,
                "max_tokens": profile.max_output_tokens,
                "request_timeout": profile.timeout_s,
                "max_retries": 0,
            }
            if model_id in {"openai/gpt-oss-20b", "openai/gpt-oss-120b"}:
                kwargs["reasoning_effort"] = "low"
            if profile.seed is not None:
                kwargs["model_kwargs"] = {"seed": profile.seed}
            return ChatGroq(**kwargs)

        if provider == "gemini":
            if not self._settings.has_gemini_credentials:
                raise ProviderError(
                    code="PROVIDER_NOT_CONFIGURED",
                    message="GEMINI_API_KEY is not configured.",
                    provider="gemini",
                    model_id=model_id,
                    retryable=False,
                    is_auth_error=True,
                )
            from langchain_google_genai import ChatGoogleGenerativeAI

            assert self._settings.gemini_api_key is not None
            return ChatGoogleGenerativeAI(
                model=model_id,
                google_api_key=self._settings.gemini_api_key,
                temperature=profile.temperature,
                max_output_tokens=profile.max_output_tokens,
                timeout=profile.timeout_s,
                max_retries=0,
                seed=profile.seed,
                include_thoughts=False,
            )

        raise ProviderError(
            code="UNSUPPORTED_PROVIDER",
            message=f"Unsupported LLM provider '{provider}'.",
            provider=provider,
            model_id=model_id,
            retryable=False,
        )

    def build_client(
        self,
        profile: ModelProfile | None = None,
        *,
        primary_override: BaseChatModel | None = None,
        fallback_override: BaseChatModel | None = None,
        base_backoff_s: float = 0.25,
    ) -> LLMProviderClient:
        """Create an injectable LLMProviderClient with optional test model overrides."""
        resolved = profile or ModelProfile(
            provider=self._settings.llm_primary_provider,
            model_id=self._settings.llm_primary_model_id,
            fallback_provider=self._settings.llm_fallback_provider,
            fallback_model_id=self._settings.llm_fallback_model_id,
            timeout_s=self._settings.llm_request_timeout_s,
        )

        primary_model = primary_override or self._build_chat_model(
            provider=resolved.provider,
            model_id=resolved.model_id,
            profile=resolved,
        )

        fallback_model = fallback_override
        fallback_provider = resolved.fallback_provider
        fallback_model_id = resolved.fallback_model_id
        if (
            fallback_model is None
            and resolved.provider != "fake"
            and fallback_provider is not None
            and fallback_model_id is not None
            and fallback_provider != resolved.provider
        ):
            try:
                fallback_model = self._build_chat_model(
                    provider=fallback_provider,
                    model_id=fallback_model_id,
                    profile=resolved,
                )
            except ProviderError:
                fallback_model = None
                fallback_provider = None
                fallback_model_id = None

        return LLMProviderClient(
            primary_model=primary_model,
            primary_provider=resolved.provider,
            primary_model_id=resolved.model_id,
            fallback_model=fallback_model,
            fallback_provider=fallback_provider,
            fallback_model_id=fallback_model_id,
            timeout_s=resolved.timeout_s,
            max_retries=self._settings.llm_max_retries,
            base_backoff_s=base_backoff_s,
        )
