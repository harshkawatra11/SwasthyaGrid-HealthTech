"""Audio types shared by the speech adapter, the provider chain and the session."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass
class AudioChunk:
    b64: str
    encoding: str  # "pcm_s16le" | "wav"
    sample_rate_hz: int
    seq: int


OnAudio = Callable[[AudioChunk], Awaitable[None]]
