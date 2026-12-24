"""Public Agent for Citizen Services.

The same tool loop as the typed agent (app.agents.tool_loop), with only the
emergency guidance and PHC finder tools and a graceful fallback.
"""

import logging
from collections.abc import Callable
from typing import Any

from app.agents.tool_loop import run_tool_loop
from app.core.config import Settings
from app.llm.router import LlmRouter, build_router
from app.prompts.system_prompt import SYSTEM_PROMPT
from app.tools.emergency_tool import get_emergency_guidance
from app.tools.maps_tool import find_nearby_phc

logger = logging.getLogger(__name__)

FALLBACK_MESSAGE = (
    "Citizen Services are currently unavailable. SARVAM_API_KEY is not configured "
    "or the Sarvam API could not be reached."
)

CITIZEN_INSTRUCTION = (
    SYSTEM_PROMPT + "\n\nYou are talking to a citizen or patient. "
    "Provide direct, helpful, and compassionate answers. If they ask about emergencies, "
    "always direct them to 108. If they ask about nearby hospitals, use your tools to find one."
)

CITIZEN_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_emergency_guidance",
            "description": "First aid steps and helpline numbers for an emergency condition.",
            "parameters": {
                "type": "object",
                "properties": {
                    "condition": {"type": "string", "description": "For example snake bite, chest pain, fever"}
                },
                "required": ["condition"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_nearby_phc",
            "description": "Health centres near a location. Only call this when the person gave coordinates.",
            "parameters": {
                "type": "object",
                "properties": {
                    "latitude": {"type": "number"},
                    "longitude": {"type": "number"},
                    "radius_km": {"type": "number", "description": "Default 10"},
                },
                "required": ["latitude", "longitude"],
            },
        },
    },
]


class PublicAgent:
    def __init__(self, settings: Settings, *, router: LlmRouter | None = None):
        self.settings = settings
        self.functions: dict[str, Callable[..., Any]] = {
            "get_emergency_guidance": get_emergency_guidance,
            "find_nearby_phc": find_nearby_phc,
        }
        self.router = router or build_router(settings, agentic=True)

    def ask(self, message: str) -> dict:
        if not self.router.configured:
            return {"answer": FALLBACK_MESSAGE, "tool_calls": [], "confidence": None}
        try:
            answer, used = run_tool_loop(
                self.router,
                system=CITIZEN_INSTRUCTION,
                message=message,
                schemas=CITIZEN_TOOL_SCHEMAS,
                functions=self.functions,
            )
        except Exception:
            logger.exception("citizen agent failed")
            return {"answer": FALLBACK_MESSAGE, "tool_calls": [], "confidence": None}
        return {"answer": answer, "tool_calls": used, "confidence": 90 if used else 70}
