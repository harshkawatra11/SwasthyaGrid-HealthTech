"""Read a photo of a paper stock register with Sarvam Document AI.

The result becomes a normal draft: the officer checks it and confirms before anything is saved.
Jobs are tracked in memory, which is enough because the service runs as a single instance.
The image is never stored or logged, and the file name from the phone is not forwarded.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from rapidfuzz import fuzz, process

from app.core.config import Settings
from app.core.exceptions import ApiError
from app.logistics.catalog import medicines
from app.register import parser
from app.register.models import MAX_UNITS, RegisterDraft, RegisterLine
from app.register.service import RegisterService

logger = logging.getLogger("swasthyagrid.register")

SOURCE = "scan:Sarvam Document AI"
LOW_CONFIDENCE = 0.6
JOB_TTL_S = 15 * 60
DAY_S = 24 * 60 * 60
MAX_ROWS = 40
DONE = ("completed", "partially_completed")
FAILED = ("failed", "rejected")

SCHEMA = {
    "type": "object",
    "properties": {
        "rows": {
            "type": "array",
            "description": "One entry per medicine row on the page, top to bottom",
            "items": {
                "type": "object",
                "properties": {
                    "medicine_name": {"type": "string", "description": "Medicine name as written on the page"},
                    "received": {"type": "integer", "description": "Units received (aaye, prapt)"},
                    "issued": {"type": "integer", "description": "Units issued to patients (diye, vitrit)"},
                    "wasted": {"type": "integer", "description": "Units expired or damaged (kharab)"},
                },
            },
        }
    },
}
INSTRUCTIONS = (
    "This is a page of a medicine stock register from a government health centre in Rajasthan, "
    "printed or handwritten in Hindi or English. Return one row per medicine. Copy every number "
    "exactly as written. Use 0 for an empty cell. Ignore opening and closing balance columns. "
    "Do not add medicines that are not on the page."
)


def image_type(data: bytes) -> tuple[str, str] | None:
    """(file name, content type) from the first bytes. The upload's own claims are not trusted."""
    if data.startswith(b"\xff\xd8\xff"):
        return "register.jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "register.png", "image/png"
    return None


def match_medicine(text: str, catalog: list[str]) -> str | None:
    table = parser.aliases(catalog)
    joined = " ".join(parser._words(parser._clean(text)))
    if not joined:
        return None
    for phrase in sorted(table, key=len, reverse=True):
        if f" {phrase} " in f" {joined} ":
            return table[phrase]
    # Whole-name similarity only: partial matching reads "BCG vaccine" as the rabies vaccine.
    # A written strength ("5mg") would drag a misspelt name under the cutoff.
    bare = " ".join(parser._STRENGTH.sub(" ", joined).split())
    hit = process.extractOne(bare, [k for k in table if len(k) >= 5], scorer=fuzz.ratio, score_cutoff=82)
    return table[hit[0]] if hit else None


def _units(value: Any) -> int:
    if isinstance(value, str):
        value = value.replace(",", "").strip()
    try:
        return min(MAX_UNITS, max(0, int(float(value or 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def _row_confidence(annotation: Any) -> float:
    """The weakest cell decides, because one wrong digit makes the row wrong."""
    if not isinstance(annotation, dict):
        return 0.9
    scores = [
        float(leaf["confidence"])
        for leaf in annotation.values()
        if isinstance(leaf, dict) and isinstance(leaf.get("confidence"), (int, float))
    ]
    return min(1.0, max(0.0, min(scores))) if scores else 0.9


def to_lines(payload: dict[str, Any]) -> list[RegisterLine]:
    rows = (payload.get("result") or {}).get("rows") or []
    notes = (payload.get("annotations") or {}).get("rows") or []
    catalogue = medicines()
    lines = []
    for i, row in enumerate(rows[:MAX_ROWS]):
        if not isinstance(row, dict):
            continue
        written = str(row.get("medicine_name") or "").strip()
        quantities = {k: _units(row.get(k)) for k in ("received", "issued", "wasted")}
        if not written and not any(quantities.values()):
            continue
        name = match_medicine(written, list(catalogue))
        confidence = _row_confidence(notes[i] if isinstance(notes, list) and i < len(notes) else None)
        note = None
        if name is None:
            note = f"not in catalogue: {written or 'unreadable name'}"
        elif confidence < LOW_CONFIDENCE:
            note = "hard to read, check against the page"
        lines.append(
            RegisterLine(
                medicine_name=name,
                unit=str(catalogue.get(name or "", {}).get("unit", "")),
                raw_span=written,
                confidence=confidence,
                note=note,
                **quantities,
            )
        )
    return lines


def _send_failed() -> ApiError:
    return ApiError(502, "The page could not be sent for reading. Please try again", "scan_failed")


def _read_failed() -> ApiError:
    return ApiError(502, "The page could not be read right now. Please try again", "scan_failed")


@dataclass
class _Job:
    facility_id: str
    created: float
    register: RegisterService
    draft: RegisterDraft | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class ScanService:
    def __init__(
        self,
        settings: Settings,
        register: RegisterService,
        *,
        clock: Callable[[], float] = time.monotonic,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.register = register
        self.clock = clock
        self._transport = transport
        self._jobs: dict[str, _Job] = {}
        self._recent: list[float] = []

    @property
    def available(self) -> bool:
        return bool(self.settings.register_scan_enabled and self.settings.sarvam_api_key)

    def _http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.settings.sarvam_api_base_url,
            headers={"api-subscription-key": self.settings.sarvam_api_key or ""},
            timeout=30.0,
            transport=self._transport,
        )

    async def submit(self, facility_id: str, data: bytes, register: RegisterService | None = None) -> str:
        """`register` receives the draft. The daily cap covers every visitor together."""
        register = register or self.register
        if not self.available:
            raise ApiError(503, "Page scanning is not configured on this server", "scan_unavailable")
        register.repo.facility(facility_id)  # 404 for an unknown id
        kind = image_type(data)
        if kind is None:
            raise ApiError(415, "Use a JPEG or PNG photo of the register page", "scan_type")
        if len(data) > self.settings.register_scan_max_bytes:
            raise ApiError(413, "That photo is too large. Use one under 10 MB", "scan_too_large")
        now = self.clock()
        self._recent = [t for t in self._recent if now - t < DAY_S]
        if len(self._recent) >= self.settings.register_scan_daily_cap:
            raise ApiError(429, "The demo's daily scan limit is used up. Speak or type the entry", "scan_limit")
        self._recent.append(now)
        name, content_type = kind
        try:
            async with self._http() as http:
                res = await http.post(
                    "/doc-ai/v1/job/extract",
                    files=[("file", (name, data, content_type))],
                    data={
                        "schema": json.dumps(SCHEMA),
                        "language": "indic",
                        "mode": "basic",
                        "output_format": "json",
                        "instructions": INSTRUCTIONS,
                    },
                )
        except httpx.HTTPError as exc:
            logger.warning("Document AI could not be reached: %s", type(exc).__name__)
            raise _send_failed() from exc
        if res.status_code not in (200, 201, 202):
            logger.warning("Document AI refused a job (%s): %s", res.status_code, res.text[:300])
            raise _send_failed()
        try:
            job_id = str(res.json()["job_id"])
        except (ValueError, KeyError, TypeError) as exc:
            logger.warning("Document AI sent an unexpected reply to a new job: %s", res.text[:300])
            raise _send_failed() from exc
        self._jobs = {k: v for k, v in self._jobs.items() if now - v.created < JOB_TTL_S}
        self._jobs[job_id] = _Job(facility_id, now, register)
        return job_id

    async def poll(self, job_id: str) -> dict[str, Any]:
        job = self._jobs.get(job_id)  # only jobs started here can be read
        if job is None:
            raise ApiError(404, "This scan has expired or does not exist", "scan_not_found")
        async with job.lock:
            if job.draft is not None:
                return {"status": "ready", "draft": job.draft}
            payload = await self._results(job_id)
            if payload is None:
                return {"status": "processing", "draft": None}
            lines = to_lines(payload)
            if not lines:
                raise ApiError(422, "No stock rows were found on this page", "scan_empty")
            job.draft = job.register.draft_from_lines(job.facility_id, lines, source=SOURCE)
            return {"status": "ready", "draft": job.draft}

    async def _results(self, job_id: str) -> dict[str, Any] | None:
        """The finished job's payload, or None when it is worth asking again."""
        path = f"/doc-ai/v1/job/{quote(job_id, safe='')}"
        try:
            async with self._http() as http:
                res = await http.get(f"{path}/status")
                if res.status_code == 429 or res.status_code >= 500:
                    return None
                if res.status_code != 200:
                    logger.warning("Document AI status failed (%s): %s", res.status_code, res.text[:300])
                    raise _read_failed()
                state = str(res.json().get("status", "")).lower()
                if state in FAILED:
                    self._jobs.pop(job_id, None)
                    raise ApiError(422, "The page could not be read. Try a sharper photo", "scan_unreadable")
                if state not in DONE:
                    return None
                res = await http.get(f"{path}/results")
                if res.status_code in (409, 429) or res.status_code >= 500:
                    return None
                if res.status_code != 200:
                    logger.warning("Document AI results failed (%s): %s", res.status_code, res.text[:300])
                    raise _read_failed()
                return res.json()
        except httpx.TransportError as exc:
            logger.warning("Document AI could not be reached: %s", type(exc).__name__)
            return None
