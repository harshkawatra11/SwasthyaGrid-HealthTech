"""Which pending delivery should go first?

Every pending stock recommendation is urgent, so asking "is this urgent?" says nothing: Sarvam
Prism answered 94 to 97 percent for all of them. The officer's real question is the order. Prism
gets the facts of every pending delivery, without the engine's own priority or confidence, and
returns the probability that each one should go first.

The recommendation engine stays the source of truth. Nothing here changes a record.
"""

import hashlib
import json
import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app.core.config import Settings
from app.llm.decisions import decide

logger = logging.getLogger("swasthyagrid.triage")

STOCK_TYPES = ("replenishment", "stock_transfer")
PRIORITY_RANK = {"critical": 0, "high": 1, "normal": 2}
TOP = 3
CACHE_SIZE = 200
INSTRUCTIONS = (
    "The district officer can approve only one delivery right now. Which one should go first, "
    "to prevent the most harm to patients?"
)


def describe(rec: dict[str, Any], facility_name: str) -> str:
    """The facts Prism sees. The engine's priority and confidence are left out on purpose."""
    return (
        f"{rec['medicine_name']} for {facility_name}. {'. '.join(rec['reasons'][:2])}. "
        f"Delivery takes {rec['eta_minutes']} minutes."
    )


class TriageService:
    def __init__(
        self,
        settings: Settings,
        facility_name: Callable[[str], str],
        *,
        ask: Callable[..., dict[str, dict[str, Any]]] = decide,
    ):
        self.settings = settings
        self._facility_name = facility_name
        self._ask = ask
        self._cache: dict[str, dict[str, float]] = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="prism")

    @property
    def available(self) -> bool:
        return bool(self.settings.prism_enabled and self.settings.sarvam_api_key)

    def _ask_in_order(self, options: list[tuple[str, str]]) -> dict[str, float]:
        answer = self._ask(
            self.settings,
            state={"situation": "Medicine deliveries waiting for approval", "pending": len(options)},
            questions={
                "send_first": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": dict(options)}
            },
        )["send_first"]["probabilities"]
        return {rec_id: float(answer[rec_id]) for rec_id, _ in options}

    def _shares(self, options: list[tuple[str, str]]) -> dict[str, float] | None:
        """Probability of going first, averaged over both list orders because order sways the model."""
        key = hashlib.sha256(json.dumps(sorted(options), ensure_ascii=False).encode()).hexdigest()
        with self._lock:
            hit = self._cache.get(key)
        if hit is not None:
            return hit
        backward = self._pool.submit(self._ask_in_order, options[::-1])
        try:
            forward = self._ask_in_order(options)
            other = backward.result()
        except Exception as exc:
            logger.warning("Prism gave no ranking: %s", exc)
            return None
        shares = {rec_id: (forward[rec_id] + other[rec_id]) / 2 for rec_id in forward}
        with self._lock:
            if len(self._cache) >= CACHE_SIZE:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = shares
        return shares

    def triage(self, recs: list[dict[str, Any]]) -> dict[str, Any]:
        """The deliveries Prism would send first, best first. Empty when there is nothing to rank."""
        out: dict[str, Any] = {
            "available": self.available,
            "model": self.settings.sarvam_prism_model,
            "compared": 0,
            "items": [],
        }
        if not self.available:
            return out
        stock = [r for r in recs if r["type"] in STOCK_TYPES and r["status"] == "pending"]
        stock.sort(key=lambda r: (PRIORITY_RANK.get(r["priority"], 3), r["id"]))
        stock = stock[: self.settings.prism_max_per_call]
        if len(stock) < 2:
            return out
        shares = self._shares(
            [(r["id"], describe(r, self._facility_name(r["target_facility_id"]))) for r in stock]
        )
        if shares is None:
            return out
        out["compared"] = len(stock)
        ranked = sorted(stock, key=lambda r: -shares[r["id"]])[: min(TOP, len(stock) - 1)]
        out["items"] = [
            {
                "recommendation_id": r["id"],
                "rank": i + 1,
                "share": round(shares[r["id"]], 3),
                "above_priority": r["priority"] != "critical",
            }
            for i, r in enumerate(ranked)
        ]
        return out
