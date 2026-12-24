"""Typed Ask: tool-calling orchestration on Sarvam.

Agent loop: user message -> the model decides which tool(s) to call -> tools
execute against services/ -> results fed back -> final natural-language answer
(see app.agents.tool_loop), with a graceful fallback if the key or the API is
unavailable or the loop stalls.

The model is used for EXPLANATION only, never prediction (docs/05-ai-engine.md):
every tool call reads already-computed forecasts and recommendations, and the model
just narrates them.
"""

import logging

from app.agents.tool_loop import run_tool_loop
from app.core.config import Settings
from app.llm.router import LlmRouter, build_router
from app.logistics.protocol import InsightsQuery, LogisticsQuery
from app.prompts.system_prompt import SYSTEM_PROMPT
from app.services.district_service import DistrictService
from app.services.forecast_service import ForecastService
from app.services.recommendation_service import RecommendationService
from app.tools.resolve import names_a_place
from app.tools.schemas import TOOL_SCHEMAS
from app.tools.v2 import build_tool_functions

logger = logging.getLogger(__name__)

FALLBACK_MESSAGE = (
    "Ask SwasthyaGrid is unavailable right now: SARVAM_API_KEY is not configured "
    "or the Sarvam API could not be reached. The rest of the dashboard (forecasts, "
    "recommendations, district map) works independently of this feature."
)


class HealthAgent:
    def __init__(
        self,
        settings: Settings,
        district: DistrictService,
        forecast: ForecastService,
        recommendation: RecommendationService,
        logistics: LogisticsQuery | None = None,
        insights: InsightsQuery | None = None,
        *,
        router: LlmRouter | None = None,
    ):
        self.settings = settings
        # When logistics/insights are not passed, the v2 tools resolve them
        # lazily from app.api.deps at call time.
        self.functions = build_tool_functions(district, forecast, recommendation, logistics, insights)
        self.router = router or build_router(settings, agentic=True)

    def ask(self, message: str) -> dict:
        if not self.router.configured:
            return {"answer": FALLBACK_MESSAGE, "tool_calls": [], "confidence": None}
        try:
            answer, used = run_tool_loop(
                self.router,
                system=SYSTEM_PROMPT,
                message=message,
                schemas=TOOL_SCHEMAS,
                first_tool_choice="required" if names_a_place(message) else "auto",
                functions=self.functions,
            )
        except Exception:
            logger.exception("typed agent failed")
            return {"answer": FALLBACK_MESSAGE, "tool_calls": [], "confidence": None}
        return {"answer": answer, "tool_calls": used, "confidence": 90 if used else 70}
