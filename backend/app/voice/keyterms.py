"""Words the speech model should expect: medicines, their short names and the districts.

Saaras v4 accepts at most 50 terms of 64 characters. Older models reject the parameter.
"""

import json

from app.logistics.catalog import medicines

MAX_TERMS = 50
MAX_CHARS = 64
_SHORT_NAMES = ("ORS", "ARV", "ASV", "TT", "PCM")
_PLACES = ("PHC", "CHC", "Kota", "Bikaner", "Alwar", "Udaipur", "Jaipur Rural")
# Unit words are left out on purpose: listed here, the live model heard "2 vial" as "2 sachet".


def keyterms() -> list[str]:
    names = [name.split(" (")[0] for name in medicines()]
    terms = dict.fromkeys([*names, *_SHORT_NAMES, *_PLACES])
    return [t for t in terms if len(t) <= MAX_CHARS][:MAX_TERMS]


def keyterms_param(model: str) -> str | None:
    """The query value for `model`, or None when the model does not take key terms."""
    return json.dumps(keyterms(), ensure_ascii=False) if model.startswith("saaras:v4") else None
