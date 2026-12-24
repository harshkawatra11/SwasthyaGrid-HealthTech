"""Tests for the provider-neutral LLM client and router (app.llm)."""

import json

import httpx
import pytest

from app.core.config import Settings
from app.llm import client as llm_client
from app.llm.client import ChatDelta, LlmHTTPError, LlmProvider, ThinkFilter, ToolCallAccumulator
from app.llm.router import LlmRouter, build_providers

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


PRIMARY = LlmProvider(name="sarvam", label="Sarvam 105B", base_url="http://localhost:8000/v1", model="sarvam-105b-conversations")
FALLBACK = LlmProvider(name="gemma4", label="gemma4 on Sarvam", base_url="https://api.example/v1", model="gemma4")


# ------------------------------------------------------------------ ThinkFilter


def test_think_filter_strips_whole_tag():
    f = ThinkFilter()
    assert f.feed("<think>reasoning here</think>Hello") == "Hello"
    assert f.flush() == ""


def test_think_filter_splits_tag_across_chunks():
    f = ThinkFilter()
    out = f.feed("<thi")
    out += f.feed("nk>x</th")
    out += f.feed("ink>Hello")
    assert out == "Hello"
    assert f.flush() == ""


def test_think_filter_flushes_trailing_partial_open_tag():
    f = ThinkFilter()
    out = f.feed("Done<")
    assert out == "Done"
    assert f.flush() == "<"


def test_think_filter_passes_through_plain_text():
    f = ThinkFilter()
    assert f.feed("just text") == "just text"
    assert f.flush() == ""


# ------------------------------------------------------------------ ToolCallAccumulator


def test_accumulator_merges_by_index():
    acc = ToolCallAccumulator()
    acc.add([{"index": 0, "id": "call_1", "function": {"name": "get_", "arguments": ""}}])
    acc.add([{"index": 0, "function": {"name": "stock", "arguments": '{"d":'}}])
    acc.add([{"index": 0, "function": {"arguments": '"kota"}'}}])
    result = acc.result()
    assert result == [{"id": "call_1", "type": "function", "function": {"name": "get_stock", "arguments": '{"d":"kota"}'}}]


def test_accumulator_falls_back_to_stable_index_when_missing():
    acc = ToolCallAccumulator()
    # First call, no index, but has an id -> starts a new call at index 0.
    acc.add([{"id": "call_1", "function": {"name": "tool_a", "arguments": "{}"}}])
    # Second call, no index, has an id -> starts a new call at index 1.
    acc.add([{"id": "call_2", "function": {"name": "tool_b", "arguments": "{}"}}])
    result = acc.result()
    assert len(result) == 2
    assert {c["function"]["name"] for c in result} == {"tool_a", "tool_b"}


def test_accumulator_preserves_extra_content():
    acc = ToolCallAccumulator()
    acc.add([{"index": 0, "id": "call_1", "function": {"name": "f", "arguments": "{}"}, "extra_content": {"sig": "abc"}}])
    result = acc.result()
    assert result[0]["extra_content"] == {"sig": "abc"}


# ------------------------------------------------------------------ _body


def test_body_respects_max_tokens_floor_and_extra_body():
    provider = LlmProvider(
        name="gemma4", label="g", base_url="https://x/v1", model="m",
        extra_body={"reasoning_effort": "low"}, max_tokens_floor=1024,
    )
    body = llm_client._body(provider, [{"role": "user", "content": "hi"}], tools=None, tool_choice="auto", max_tokens=320, temperature=0.3, stream=True)
    assert body["max_tokens"] == 1024
    assert body["reasoning_effort"] == "low"
    assert "tools" not in body
    assert body["stream"] is True


def test_body_includes_tools_when_present():
    provider = LlmProvider(name="sarvam", label="s", base_url="https://x/v1", model="m")
    tools = [{"type": "function", "function": {"name": "f"}}]
    body = llm_client._body(provider, [], tools=tools, tool_choice="none", max_tokens=100, temperature=0.4, stream=False)
    assert body["tools"] == tools
    assert body["tool_choice"] == "none"


# ------------------------------------------------------------------ build_providers


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **overrides)


def test_voice_order_and_headers():
    providers = build_providers(_settings(sarvam_api_key="s"))
    assert [p.model for p in providers] == ["sarvam-105b-conversations", "gemma4"]
    first = providers[0]
    assert first.url == "https://api.sarvam.ai/v2/chat/completions"
    assert first.headers()["api-subscription-key"] == "s"
    assert "authorization" not in first.headers()
    assert first.extra_body == {}


def test_agentic_order_starts_with_the_reasoning_model():
    providers = build_providers(_settings(sarvam_api_key="s"), agentic=True)
    assert [p.model for p in providers] == ["sarvam-105b", "sarvam-105b-conversations", "gemma4"]
    assert providers[0].extra_body == {"reasoning_effort": "low"}
    assert providers[0].max_tokens_floor == 1024


def test_no_key_means_no_providers():
    assert build_providers(_settings(sarvam_api_key=None)) == []


# ------------------------------------------------------------------ stream_chat / chat_completion over MockTransport


def _sse(lines: list[str]) -> bytes:
    return ("\n".join(f"data: {line}" if line != "[DONE]" else "data: [DONE]" for line in lines) + "\n\n").encode()


def _delta_chunk(content: str | None = None, tool_calls=None, finish_reason=None) -> str:
    choice: dict = {"delta": {}}
    if content is not None:
        choice["delta"]["content"] = content
    if tool_calls is not None:
        choice["delta"]["tool_calls"] = tool_calls
    if finish_reason is not None:
        choice["finish_reason"] = finish_reason
    return json.dumps({"choices": [choice]})


async def test_stream_chat_yields_deltas_and_filters_think():
    body = _sse([_delta_chunk(content="<think>plan</think>Hello "), _delta_chunk(content="world"), "[DONE]"])

    def handler(request):
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    deltas = []
    async for d in llm_client.stream_chat(provider=PRIMARY, messages=[{"role": "user", "content": "hi"}], client=client):
        deltas.append(d)
    await client.aclose()
    text = "".join(d.content or "" for d in deltas)
    assert text == "Hello world"


async def test_stream_chat_raises_llm_http_error_on_non_200():
    def handler(request):
        return httpx.Response(503, text="busy", headers={"retry-after": "2"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with pytest.raises(LlmHTTPError) as exc_info:
        async for _ in llm_client.stream_chat(provider=PRIMARY, messages=[], client=client):
            pass
    await client.aclose()
    assert exc_info.value.status_code == 503
    assert exc_info.value.retry_after == 2.0
    assert exc_info.value.provider == "sarvam"


async def test_chat_completion_strips_think_and_returns_tool_calls():
    payload = {
        "choices": [{"message": {"content": "<think>x</think>answer", "tool_calls": [{"id": "1"}]}, "finish_reason": "tool_calls"}]
    }

    def handler(request):
        return httpx.Response(200, json=payload)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    result = await llm_client.chat_completion(provider=FALLBACK, messages=[], tools=[], client=client)
    await client.aclose()
    assert result.content == "answer"
    assert result.tool_calls == [{"id": "1"}]
    assert result.finish_reason == "tool_calls"


def test_chat_completion_sync_strips_think():
    payload = {"choices": [{"message": {"content": "<think>x</think>hello"}, "finish_reason": "stop"}]}

    def handler(request):
        return httpx.Response(200, json=payload)

    import unittest.mock

    real_client = httpx.Client(transport=httpx.MockTransport(handler))
    with unittest.mock.patch("httpx.Client", return_value=real_client):
        result = llm_client.chat_completion_sync(provider=FALLBACK, messages=[])
    assert result.content == "hello"


# ------------------------------------------------------------------ LlmRouter failover


class _FakeDeltaStream:
    """Monkeypatchable stand-in for llm_client.stream_chat keyed by provider name."""

    def __init__(self, responses: dict[str, list]):
        self.responses = responses
        self.calls: list[str] = []

    async def __call__(self, *, provider, **kw):
        self.calls.append(provider.name)
        resp = self.responses[provider.name]
        for item in resp:
            if isinstance(item, Exception):
                raise item
            yield item


async def test_router_stream_chat_fails_over_before_first_delta(monkeypatch):
    fake = _FakeDeltaStream({"sarvam": [LlmHTTPError(503, "down", provider="sarvam")], "gemma4": [ChatDelta(content="hi")]})
    monkeypatch.setattr(llm_client, "stream_chat", fake)
    router = LlmRouter([PRIMARY, FALLBACK])
    deltas = [d async for d in router.stream_chat(messages=[])]
    assert [d.content for d in deltas] == ["hi"]
    assert router.last_label == FALLBACK.label
    assert fake.calls == ["sarvam", "gemma4"]


async def test_router_does_not_failover_after_first_delta_yielded(monkeypatch):
    async def flaky(*, provider, **kw):
        yield ChatDelta(content="partial")
        raise LlmHTTPError(500, "dropped", provider=provider.name)

    monkeypatch.setattr(llm_client, "stream_chat", flaky)
    router = LlmRouter([PRIMARY, FALLBACK])
    collected = []
    with pytest.raises(LlmHTTPError):
        async for d in router.stream_chat(messages=[]):
            collected.append(d)
    assert [c.content for c in collected] == ["partial"]


async def test_router_parks_failed_provider_for_cooldown(monkeypatch):
    clock = [0.0]
    fake = _FakeDeltaStream({
        "sarvam": [LlmHTTPError(503, "down", provider="sarvam")],
        "gemma4": [ChatDelta(content="hi")],
    })
    monkeypatch.setattr(llm_client, "stream_chat", fake)
    router = LlmRouter([PRIMARY, FALLBACK], cooldown_s=60.0, clock=lambda: clock[0])
    _ = [d async for d in router.stream_chat(messages=[])]
    assert fake.calls == ["sarvam", "gemma4"]

    # Second call within the cooldown window should skip the primary entirely.
    fake.calls.clear()
    fake.responses["gemma4"] = [ChatDelta(content="hi2")]
    clock[0] = 10.0
    _ = [d async for d in router.stream_chat(messages=[])]
    assert fake.calls == ["gemma4"]

    # After the cooldown elapses, the primary is retried.
    fake.calls.clear()
    fake.responses["sarvam"] = [ChatDelta(content="back")]
    clock[0] = 61.0
    deltas = [d async for d in router.stream_chat(messages=[])]
    assert fake.calls == ["sarvam"]
    assert deltas[0].content == "back"


async def test_router_chat_completion_failover(monkeypatch):
    from app.llm.client import ChatResult

    async def fake_completion(*, provider, **kw):
        if provider.name == "sarvam":
            raise LlmHTTPError(500, "down", provider="sarvam")
        return ChatResult(content="ok", tool_calls=None, finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat_completion", fake_completion)
    router = LlmRouter([PRIMARY, FALLBACK])
    result = await router.chat_completion(messages=[])
    assert result.content == "ok"
    assert router.last_label == FALLBACK.label


def test_router_complete_sync_failover(monkeypatch):
    from app.llm.client import ChatResult

    def fake_sync(*, provider, **kw):
        if provider.name == "sarvam":
            raise LlmHTTPError(500, "down", provider="sarvam")
        return ChatResult(content="sync-ok", tool_calls=None, finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat_completion_sync", fake_sync)
    router = LlmRouter([PRIMARY, FALLBACK])
    result, provider = router.complete_sync(messages=[])
    assert result.content == "sync-ok"
    assert provider.name == "gemma4"


def test_complete_sync_budget_covers_every_provider(monkeypatch):
    now = [0.0]
    timeouts = []

    def hang(*, provider, timeout, **kw):
        timeouts.append(timeout)
        now[0] += timeout
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(llm_client, "chat_completion_sync", hang)
    third = LlmProvider(name="third", label="t", base_url="https://x/v2", model="m")
    router = LlmRouter([PRIMARY, FALLBACK, third], clock=lambda: now[0])
    with pytest.raises(httpx.ReadTimeout):
        router.complete_sync(messages=[], timeout=20.0, budget_s=30.0)
    assert timeouts == [20.0, 10.0]


def test_router_configured_and_primary_label():
    router = LlmRouter([PRIMARY, FALLBACK])
    assert router.configured is True
    assert router.primary_label == "Sarvam 105B"
    empty = LlmRouter([])
    assert empty.configured is False
    assert empty.primary_label is None


# ------------------------------------------------------------------ fallback over HTTP


async def test_router_fails_over_to_sarvam_over_http(monkeypatch):
    """The conversations model is down, so the Sarvam-hosted fallback answers."""
    s = _settings(sarvam_api_key="s")
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["api-subscription-key"] == "s"
        model = json.loads(request.content)["model"]
        seen.append(model)
        if model == s.sarvam_chat_model:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, content=_sse([_delta_chunk(content="namaste"), "[DONE]"]))

    real = httpx.AsyncClient
    monkeypatch.setattr(
        llm_client.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler))
    )
    router = LlmRouter(build_providers(s))
    deltas = [d.content async for d in router.stream_chat(messages=[])]
    assert deltas == ["namaste"]
    assert seen == ["sarvam-105b-conversations", "gemma4"]
    assert router.last_label == "gemma4 on Sarvam"


def test_chat_completion_sync_sends_tools(monkeypatch):
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    real = httpx.Client
    monkeypatch.setattr(llm_client.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler)))
    tools = [{"type": "function", "function": {"name": "f"}}]
    llm_client.chat_completion_sync(provider=PRIMARY, messages=[], tools=tools, tool_choice="none")
    assert bodies[0]["tools"] == tools and bodies[0]["tool_choice"] == "none"
