"""Unit tests for Stage 3 LLM provider adapter, retries, fallback, and FakeChatModel."""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langchain_groq import ChatGroq
from pydantic import BaseModel, SecretStr

from app.agents.provider import (
    FakeChatModel,
    LLMProviderClient,
    LLMProviderFactory,
    ProviderError,
    StructuredOutputParseError,
)
from app.core.config import Settings
from app.schemas.agent import ModelProfile


class _SampleOut(BaseModel):
    answer: str
    score: int


class _FakeHttpError(Exception):
    def __init__(self, msg: str, status_code: int) -> None:
        super().__init__(msg)
        self.status_code = status_code


def _settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **overrides)  # type: ignore[arg-type]


async def test_fake_chat_model_records_calls_and_usage() -> None:
    """FakeChatModel executes scripted responses and captures tool bindings and token usage."""

    @tool
    def ping(x: str) -> str:
        """Ping tool."""
        return x

    fake = FakeChatModel(
        responses=[
            AIMessage(
                content="Calling tool",
                usage_metadata={"input_tokens": 12, "output_tokens": 5, "total_tokens": 17},
            )
        ]
    )
    client = LLMProviderClient(
        primary_model=fake,
        primary_provider="fake",
        primary_model_id="fake-v1",
        max_retries=0,
    )

    res = await client.ainvoke_chat([HumanMessage(content="hello")], tools=[ping])
    assert res.raw_text == "Calling tool"
    assert res.input_tokens == 12
    assert res.output_tokens == 5
    assert res.total_tokens == 17
    assert res.fallback_used is False
    assert fake.recorded_calls[0].bound_tool_names == ["ping"]


async def test_retries_transient_error_then_succeeds() -> None:
    """Transient 503/timeout errors are retried up to max_retries before succeeding."""
    fake = FakeChatModel(
        responses=[
            _FakeHttpError("Service unavailable", status_code=503),
            AIMessage(content="Recovered"),
        ]
    )
    client = LLMProviderClient(
        primary_model=fake,
        primary_provider="groq",
        primary_model_id="openai/gpt-oss-120b",
        max_retries=2,
        base_backoff_s=0.001,
    )

    res = await client.ainvoke_chat([HumanMessage(content="hi")])
    assert res.raw_text == "Recovered"
    assert res.attempts == 2
    assert res.fallback_used is False


async def test_no_retry_and_no_secret_leak_on_auth_error() -> None:
    """Invalid credentials fail immediately with 0 retries and redact any secret tokens."""
    primary = FakeChatModel(
        responses=[
            _FakeHttpError("Invalid API key gsk_secret_12345", status_code=401),
            AIMessage(content="Should not reach"),
        ]
    )
    fallback = FakeChatModel(responses=[AIMessage(content="Fallback")])
    client = LLMProviderClient(
        primary_model=primary,
        primary_provider="groq",
        primary_model_id="openai/gpt-oss-120b",
        fallback_model=fallback,
        fallback_provider="gemini",
        fallback_model_id="gemini-2.5-flash",
        max_retries=2,
        base_backoff_s=0.001,
    )

    with pytest.raises(ProviderError) as exc_info:
        await client.ainvoke_chat([HumanMessage(content="hi")])

    assert exc_info.value.code == "PROVIDER_AUTH_ERROR"
    assert exc_info.value.is_auth_error is True
    assert "gsk_secret_12345" not in exc_info.value.message
    assert len(primary.recorded_calls) == 1
    assert len(fallback.recorded_calls) == 0


async def test_fallback_triggered_after_transient_primary_exhaustion() -> None:
    """When primary exhausts retries on rate limit/5xx, configured fallback executes."""
    primary = FakeChatModel(
        responses=[
            _FakeHttpError("Rate limit", status_code=429),
            _FakeHttpError("Rate limit", status_code=429),
        ]
    )
    fallback = FakeChatModel(responses=[AIMessage(content="Gemini rescued")])
    client = LLMProviderClient(
        primary_model=primary,
        primary_provider="groq",
        primary_model_id="openai/gpt-oss-120b",
        fallback_model=fallback,
        fallback_provider="gemini",
        fallback_model_id="gemini-2.5-flash",
        max_retries=1,
        base_backoff_s=0.001,
    )

    res = await client.ainvoke_chat([HumanMessage(content="hi")])
    assert res.raw_text == "Gemini rescued"
    assert res.fallback_used is True
    assert res.provider == "gemini"
    assert res.model_id == "gemini-2.5-flash"
    assert res.fallback_reason is not None and "PROVIDER_RATE_LIMIT" in res.fallback_reason


async def test_timeout_enforced_and_structured_output_parsed() -> None:
    """Timeouts map to PROVIDER_TIMEOUT and separate structured calls parse Pydantic models."""
    slow = FakeChatModel(responses=[AIMessage(content="late")], delay_s=0.2)
    slow_client = LLMProviderClient(
        primary_model=slow,
        primary_provider="fake",
        primary_model_id="slow",
        timeout_s=0.02,
        max_retries=0,
    )
    with pytest.raises(ProviderError) as exc_info:
        await slow_client.ainvoke_chat([HumanMessage(content="hi")])
    assert exc_info.value.code == "PROVIDER_TIMEOUT"

    structured_fake = FakeChatModel(
        responses=[
            AIMessage(content='```json\n{"answer": "ok", "score": 9}\n```'),
            AIMessage(content="not valid json"),
        ]
    )
    ok_client = LLMProviderClient(
        primary_model=structured_fake,
        primary_provider="fake",
        primary_model_id="fake-struct",
        max_retries=0,
    )
    res = await ok_client.ainvoke_structured([HumanMessage(content="give json")], _SampleOut)
    assert isinstance(res.structured_output, _SampleOut)
    assert res.structured_output.answer == "ok"
    assert res.structured_output.score == 9

    with pytest.raises(StructuredOutputParseError):
        await ok_client.ainvoke_structured([HumanMessage(content="bad json")], _SampleOut)


@pytest.mark.parametrize(
    ("model_id", "mode"),
    [("openai/gpt-oss-120b", "json_schema"), ("other-groq-model", "json_object")],
)
async def test_groq_finalization_schema_and_parse_failure(monkeypatch, model_id, mode) -> None:
    chat = ChatGroq(model=model_id, api_key=SecretStr("gsk_dummy_test_key"))
    calls = 0

    async def create(**kwargs):
        nonlocal calls
        calls += 1
        response_format = kwargs["response_format"]
        assert response_format["type"] == mode
        if mode == "json_schema":
            definition = response_format["json_schema"]
            assert definition["strict"] is True
            assert set(definition["schema"]["required"]) == {"answer", "score"}
        contents = ['{"answer":"ok","score":9}', '{"answer":"sensitive raw model text"}']
        return {
            "choices": [
                {"message": {"role": "assistant", "content": contents[calls - 1]},
                 "finish_reason": "stop"}
            ]
        }

    monkeypatch.setattr(chat.async_client, "create", create)
    client = LLMProviderClient(
        primary_model=chat, primary_provider="groq", primary_model_id=model_id,
    )
    messages = [HumanMessage(content="Return JSON.")]
    valid = await client.ainvoke_structured(messages, _SampleOut)
    assert valid.structured_output == _SampleOut(answer="ok", score=9)
    with pytest.raises(StructuredOutputParseError, match=r"score \(missing\)") as error:
        await client.ainvoke_structured(messages, _SampleOut)
    assert "sensitive raw model text" not in str(error.value)
    assert calls == 2


async def test_cancellation_propagates_cleanly() -> None:
    """Asyncio task cancellation must not be swallowed by retry logic."""
    slow = FakeChatModel(responses=[AIMessage(content="never")], delay_s=1.0)
    client = LLMProviderClient(
        primary_model=slow,
        primary_provider="fake",
        primary_model_id="slow",
        timeout_s=5.0,
        max_retries=2,
    )
    task = asyncio.create_task(client.ainvoke_chat([HumanMessage(content="hi")]))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_factory_builds_real_groq_and_gemini_without_network_and_fails_missing_key() -> None:
    """Factory validates credentials and builds ChatGroq/ChatGoogleGenerativeAI cleanly."""
    no_key_factory = LLMProviderFactory(_settings())
    with pytest.raises(ProviderError, match="GROQ_API_KEY"):
        no_key_factory.build_client(ModelProfile(provider="groq", model_id="openai/gpt-oss-120b"))

    configured_factory = LLMProviderFactory(
        _settings(
            groq_api_key=SecretStr("gsk_dummy_test_key"),
            gemini_api_key=SecretStr("AIza_dummy_test_key"),
        )
    )
    client = configured_factory.build_client(
        ModelProfile(
            provider="groq",
            model_id="openai/gpt-oss-120b",
            fallback_provider="gemini",
            fallback_model_id="gemini-2.5-flash",
        )
    )
    assert client._primary_provider == "groq"
    assert client._fallback_provider == "gemini"


def test_classify_provider_error_extracts_retry_after_and_tool_use_glitch() -> None:
    """Rate limit hints parse Retry-After / body timings and tool_use_failed is retryable."""
    from types import SimpleNamespace

    from app.agents.provider import classify_provider_error

    hdr_exc = _FakeHttpError("Rate limit", status_code=429)
    hdr_exc.response = SimpleNamespace(status_code=429, headers={"Retry-After": "4.5"})  # type: ignore[attr-defined]
    classified_hdr = classify_provider_error(hdr_exc, provider="groq", model_id="m")
    assert classified_hdr.code == "PROVIDER_RATE_LIMIT"
    assert classified_hdr.retryable is True
    assert classified_hdr.retry_after_s == 4.5

    msg_exc = _FakeHttpError("Rate limit reached. Please try again in 750ms.", status_code=429)
    classified_msg = classify_provider_error(msg_exc, provider="groq", model_id="m")
    assert classified_msg.retry_after_s == 0.75

    tool_exc = _FakeHttpError("tool_use_failed: attempted to call tool 'json'", status_code=400)
    classified_tool = classify_provider_error(tool_exc, provider="groq", model_id="m")
    assert classified_tool.code == "PROVIDER_TOOL_USE_FAILED"
    assert classified_tool.retryable is True

    unimpl_exc = _FakeHttpError("structured output is unavailable", status_code=501)
    classified_501 = classify_provider_error(
        unimpl_exc, provider="ollama", model_id="gemma4:12b-mlx"
    )
    assert classified_501.code == "PROVIDER_UNSUPPORTED_FEATURE"
    assert classified_501.retryable is False


def test_factory_builds_local_ollama_client_and_fails_when_unconfigured() -> None:
    """Factory builds ChatOllama with local defaults while keeping groq/gemini options."""
    ollama_factory = LLMProviderFactory(
        _settings(
            ollama_base_url="http://127.0.0.1:11434/",
            llm_primary_provider="ollama",
            llm_primary_model_id="gemma4:12b-mlx",
        )
    )
    client = ollama_factory.build_client(
        ModelProfile(
            provider="ollama",
            model_id="gemma4:12b-mlx",
            fallback_provider=None,
            fallback_model_id=None,
        )
    )
    assert client._primary_provider == "ollama"
    assert client._primary_model_id == "gemma4:12b-mlx"
    assert client._primary_model.__class__.__name__ == "ChatOllama"

    disabled_factory = LLMProviderFactory(_settings(ollama_base_url=""))
    with pytest.raises(ProviderError, match="OLLAMA_BASE_URL"):
        disabled_factory.build_client(ModelProfile(provider="ollama", model_id="gemma4:12b-mlx"))
