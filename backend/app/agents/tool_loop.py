"""Question, tool calls, answer: the loop behind both typed agents.

The model only explains. Every number comes from a tool that reads the same services as
the dashboard.
"""

import json
import logging
import time
from collections.abc import Callable
from typing import Any

from app.llm.router import LlmRouter

logger = logging.getLogger("swasthyagrid.agents")

MAX_ROUNDS = 5
DEADLINE_S = 38.0  # the frontend proxy gives up at 45 s
CALL_TIMEOUT_S = 20.0
MAX_TOOL_CHARS = 6000


def _run_tool(functions: dict[str, Callable[..., Any]], call: dict[str, Any]) -> str:
    fn = call.get("function") or {}
    name = fn.get("name", "")
    if name not in functions:
        return json.dumps({"error": f"unknown tool {name}"})
    try:
        args = json.loads(fn.get("arguments") or "{}")
        result = functions[name](**args)
    except Exception as exc:
        logger.warning("tool %s failed: %s", name, exc)
        return json.dumps({"error": f"{name} could not run with those arguments"})
    payload = getattr(result, "llm", result)
    return json.dumps(payload, ensure_ascii=False, default=str)[:MAX_TOOL_CHARS]


def run_tool_loop(
    router: LlmRouter,
    *,
    system: str,
    message: str,
    schemas: list[dict[str, Any]],
    functions: dict[str, Callable[..., Any]],
    first_tool_choice: str = "auto",
    clock: Callable[[], float] = time.monotonic,
) -> tuple[str, list[str]]:
    """Returns (answer, names of the tools used). Raises when no answer could be produced."""
    started = clock()
    used: list[str] = []
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": message},
    ]
    for round_no in range(MAX_ROUNDS + 1):
        remaining = DEADLINE_S - (clock() - started)
        if remaining <= 1:
            raise TimeoutError("the assistant ran out of time")
        final = round_no == MAX_ROUNDS
        result, _ = router.complete_sync(
            messages=messages,
            tools=schemas,
            tool_choice="none" if final else first_tool_choice if round_no == 0 else "auto",
            max_tokens=1200,
            temperature=0.2,
            timeout=CALL_TIMEOUT_S,
            budget_s=remaining,
        )
        calls = result.tool_calls or []
        if final or not calls:
            if result.content:
                return result.content, used
            raise RuntimeError("the model returned an empty answer")
        messages.append({"role": "assistant", "content": result.content or "", "tool_calls": calls})
        for call in calls:
            used.append((call.get("function") or {}).get("name", ""))
            messages.append(
                {"role": "tool", "tool_call_id": call.get("id", ""), "content": _run_tool(functions, call)}
            )
    raise RuntimeError("unreachable")
