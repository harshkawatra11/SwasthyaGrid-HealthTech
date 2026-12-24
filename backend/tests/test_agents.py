"""The typed agents and their tool loop, with a scripted router in place of Sarvam."""

import json
from typing import Any

from app.agents import health_agent, public_agent
from app.agents.health_agent import HealthAgent
from app.agents.public_agent import CITIZEN_TOOL_SCHEMAS, PublicAgent
from app.api.deps import get_district_service, get_forecast_service, get_recommendation_service
from app.core.config import Settings
from app.llm.client import ChatResult


class ScriptedRouter:
    """`complete_sync` pops the next scripted reply; an exception in the script is raised."""

    def __init__(self, *replies: ChatResult | Exception):
        self.replies = list(replies)
        self.calls: list[dict[str, Any]] = []
        self.configured = True

    def complete_sync(self, **kw: Any) -> tuple[ChatResult, None]:
        self.calls.append({**kw, "messages": list(kw["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply, None


def _calls(name: str, args: dict[str, Any] | None = None) -> ChatResult:
    call = {"id": "call_1", "type": "function", "function": {"name": name, "arguments": json.dumps(args or {})}}
    return ChatResult(content=None, tool_calls=[call], finish_reason="tool_calls")


def _answer(text: str) -> ChatResult:
    return ChatResult(content=text, tool_calls=None, finish_reason="stop")


def _agent(router: ScriptedRouter | None = None, **settings: Any) -> HealthAgent:
    return HealthAgent(
        Settings(_env_file=None, **settings),
        get_district_service(),
        get_forecast_service(),
        get_recommendation_service(),
        router=router,  # type: ignore[arg-type]
    )


def test_one_tool_call_then_an_answer():
    router = ScriptedRouter(_calls("get_district_briefing", {"district": "Kota"}), _answer("Kota is fine."))
    out = _agent(router).ask("How is Kota?")
    assert out == {"answer": "Kota is fine.", "tool_calls": ["get_district_briefing"], "confidence": 90}
    assert [c["tool_choice"] for c in router.calls] == ["required", "auto"]  # Kota was named
    tool_message = router.calls[1]["messages"][-1]
    assert tool_message["role"] == "tool" and tool_message["tool_call_id"] == "call_1"
    assert json.loads(tool_message["content"])["district"] == "Kota"


def test_an_unknown_tool_is_reported_to_the_model():
    router = ScriptedRouter(_calls("delete_everything"), _answer("I cannot do that."))
    out = _agent(router).ask("delete")
    assert out["answer"] == "I cannot do that."
    assert "error" in json.loads(router.calls[1]["messages"][-1]["content"])


def test_after_five_tool_rounds_the_last_call_must_answer():
    rounds = [_calls("get_district_briefing", {"district": "Kota"}) for _ in range(5)]
    router = ScriptedRouter(*rounds, _answer("Done."))
    out = _agent(router).ask("Keep looking")
    assert out["answer"] == "Done." and len(out["tool_calls"]) == 5
    assert [c["tool_choice"] for c in router.calls] == ["auto"] * 5 + ["none"]


def test_an_error_gives_the_fallback_message():
    out = _agent(ScriptedRouter(RuntimeError("boom"))).ask("hello")
    assert out == {"answer": health_agent.FALLBACK_MESSAGE, "tool_calls": [], "confidence": None}


def test_no_key_gives_the_fallback_message():
    out = _agent(sarvam_api_key=None).ask("hello")
    assert out["answer"] == health_agent.FALLBACK_MESSAGE and out["confidence"] is None
    citizen = PublicAgent(Settings(_env_file=None, sarvam_api_key=None)).ask("hello")
    assert citizen["answer"] == public_agent.FALLBACK_MESSAGE


def test_citizen_agent_runs_its_own_tools():
    router = ScriptedRouter(_calls("get_emergency_guidance", {"condition": "snake bite"}), _answer("Call 108."))
    agent = PublicAgent(Settings(_env_file=None), router=router)  # type: ignore[arg-type]
    out = agent.ask("A snake bit me")
    assert out["tool_calls"] == ["get_emergency_guidance"]
    assert json.loads(router.calls[1]["messages"][-1]["content"])["condition"] == "Snake Bite"
    assert {s["function"]["name"] for s in CITIZEN_TOOL_SCHEMAS} == set(agent.functions)
