"""Smallest possible Sarvam call, using the official SDK.

Run from backend/: python scripts/hello_sarvam.py
Reads SARVAM_API_KEY from backend/.env or the environment. The key is never printed.
"""

import sys
from pathlib import Path

from sarvamai import SarvamAI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings

key = get_settings().sarvam_api_key
if not key:
    sys.exit("SARVAM_API_KEY is not set. Add it to backend/.env and run this again.")

client = SarvamAI(api_subscription_key=key)
response = client.chat.completions_v2(
    model="sarvam-105b-conversations",
    messages=[{"role": "user", "content": "Namaste! Ek line mein batao, stockout kya hota hai?"}],
)
print(response.choices[0].message.content)
