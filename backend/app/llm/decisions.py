"""Sarvam Prism: probabilities for typed questions about one state."""

from typing import Any

import httpx

from app.core.config import Settings


class DecisionError(RuntimeError):
    def __init__(self, status_code: int, body: str):
        super().__init__(f"Prism failed ({status_code}): {body[:300]}")
        self.status_code = status_code


def decide(
    settings: Settings,
    *,
    state: dict[str, Any],
    questions: dict[str, dict[str, Any]],
    client: httpx.Client | None = None,
) -> dict[str, dict[str, Any]]:
    """Answers keyed by question id."""
    url = settings.sarvam_api_base_url.rstrip("/") + "/v2/systemone"
    headers = {
        "api-subscription-key": settings.sarvam_api_key or "",
        "content-type": "application/json",
    }
    body = {"model": settings.sarvam_prism_model, "state": state, "questions": questions}
    http = client or httpx.Client(timeout=settings.prism_timeout_s)
    try:
        res = http.post(url, headers=headers, json=body)
    finally:
        if client is None:
            http.close()
    if res.status_code != 200:
        raise DecisionError(res.status_code, res.text)
    data = res.json()
    return data.get("answers", data)
