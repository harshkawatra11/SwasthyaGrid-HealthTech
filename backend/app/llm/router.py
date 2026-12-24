"""Ordered LLM providers, all Sarvam models on one key and endpoint.

The conversations model answers first, with a Sarvam-hosted model behind it. Typed
questions put the reasoning model in front of both.

Fails over only before the first streamed delta (never mid-answer) and parks a failed
provider for `cooldown_s` so an unavailable model costs one attempt, not one per turn.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from app.core.config import Settings
from app.llm import client
from app.llm.client import ChatDelta, ChatResult, LlmProvider

logger = logging.getLogger("swasthyagrid.llm")

def build_providers(settings: Settings, *, agentic: bool = False) -> list[LlmProvider]:
    """Sarvam models in order of preference. All of them share one key and endpoint.

    Voice, register parsing and the briefing start with the conversations model, which does
    not spend time reasoning. `agentic` puts the reasoning model first, for typed questions.
    """
    if not settings.sarvam_api_key:
        return []

    def provider(name: str, label: str, model: str, **kw: Any) -> LlmProvider:
        return LlmProvider(
            name=name,
            label=label,
            base_url=settings.sarvam_chat_base_url,
            model=model,
            api_key=settings.sarvam_api_key,
            auth_header="api-subscription-key",
            **kw,
        )

    conversations = provider("sarvam", "Sarvam 105B", settings.sarvam_chat_model)
    fallback = provider(
        settings.sarvam_fallback_model, f"{settings.sarvam_fallback_model} on Sarvam", settings.sarvam_fallback_model
    )
    if not agentic:
        return [conversations, fallback]
    reasoning = provider(
        "sarvam-105b",
        "Sarvam 105B (reasoning)",
        settings.sarvam_agent_model,
        extra_body={"reasoning_effort": settings.sarvam_agent_reasoning_effort},
        max_tokens_floor=1024,  # reasoning tokens count towards max_tokens
    )
    return [reasoning, conversations, fallback]


class LlmRouter:
    def __init__(
        self,
        providers: list[LlmProvider],
        *,
        cooldown_s: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.providers = providers
        self.cooldown_s = cooldown_s
        self._clock = clock
        self._down_until: dict[str, float] = {}
        self.last_provider: LlmProvider | None = None

    @property
    def configured(self) -> bool:
        return bool(self.providers)

    @property
    def primary_label(self) -> str | None:
        return self.providers[0].label if self.providers else None

    @property
    def last_label(self) -> str | None:
        return self.last_provider.label if self.last_provider else None

    def _candidates(self) -> list[LlmProvider]:
        now = self._clock()
        live = [p for p in self.providers if self._down_until.get(p.name, 0.0) <= now]
        return live or list(self.providers)

    def _failed(self, p: LlmProvider, exc: BaseException) -> None:
        self._down_until[p.name] = self._clock() + self.cooldown_s
        logger.warning("LLM provider %s failed (%s); trying the next one", p.name, exc)

    async def stream_chat(self, **kw) -> AsyncIterator[ChatDelta]:
        last: BaseException | None = None
        for p in self._candidates():
            started = False
            try:
                async for delta in client.stream_chat(provider=p, **kw):
                    if not started:
                        started = True
                        self.last_provider = p
                    yield delta
                self.last_provider = p
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if started:
                    raise
                last = exc
                self._failed(p, exc)
        raise last or RuntimeError("no LLM provider configured")

    async def chat_completion(self, **kw) -> ChatResult:
        last: BaseException | None = None
        for p in self._candidates():
            try:
                res = await client.chat_completion(provider=p, **kw)
                self.last_provider = p
                return res
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last = exc
                self._failed(p, exc)
        raise last or RuntimeError("no LLM provider configured")

    def complete_sync(self, *, budget_s: float | None = None, **kw) -> tuple[ChatResult, LlmProvider]:
        """`budget_s` limits the whole call, so trying several providers cannot multiply the wait."""
        last: BaseException | None = None
        started = self._clock()
        timeout = kw.get("timeout", 20.0)
        for p in self._candidates():
            if budget_s is not None:
                remaining = budget_s - (self._clock() - started)
                if remaining <= 1:
                    break
                kw["timeout"] = min(timeout, remaining)
            try:
                return client.chat_completion_sync(provider=p, **kw), p
            except Exception as exc:
                last = exc
                self._failed(p, exc)
        raise last or RuntimeError("no LLM provider configured")


def build_router(settings: Settings, *, agentic: bool = False) -> LlmRouter:
    return LlmRouter(build_providers(settings, agentic=agentic))
