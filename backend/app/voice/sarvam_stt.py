"""Sarvam realtime STT websocket client.

saaras:v4, linear16 mono 16kHz, "fast" stream_type for the lowest
latency, "auto" language for Hinglish code-switching by default (a district
officer may ask half in English, half in Hindi, in one sentence).

The previous model, saaras:v3-realtime, is the second tier (see app.voice.providers).

Ported from the verified contract in
nari-kavach/apps/relay/src/sarvam/stt-ws.ts, extended for voice v2:

- `parse_stt_event` turns raw events (discriminator key `event`) into typed
  `SttEvent`s: VAD start/end, partial and final transcripts (with `language`),
  errors.
- `SttHandle.flush()` sends trailing silence and then `{"event":"flush"}` for
  hold-to-talk.
- A server close for idleness waits for the next audio to reconnect.
- If the socket drops, the handle reconnects (a few attempts) and keeps the
  last second of audio (10 frames of 100 ms, oldest dropped first) so speech
  spoken during the reconnect is not lost.
"""

import asyncio
import base64
import contextlib
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode

import websockets
from websockets.asyncio.client import ClientConnection

logger = logging.getLogger("swasthyagrid.voice")

SARVAM_STT_WS_BASE = "wss://api.sarvam.ai/speech-to-text-realtime/ws"

PREROLL_FRAMES = 10  # about 1 s at 100 ms per frame
MAX_RECONNECTS = 3
RECONNECT_DELAY_S = 0.3
# After 60 s without audio Sarvam sends a "fatal" error event with this code, then closes with 1008.
IDLE_ERROR_CODE = "inactivity_timeout"
IDLE_CLOSE_CODE = 1008
SILENCE_FRAME = base64.b64encode(b"\x00\x00" * 1600).decode()  # 100 ms at 16 kHz
FLUSH_SILENCE_FRAMES = 8  # longer than silence_duration_ms, so the server ends the utterance
FLUSH_RECONNECT_WAIT_S = 3.0

OnEvent = Callable[[dict[str, Any]], Awaitable[None]]
# Returns True when the caller took over (provider failover), so no reconnect is needed.
OnDrop = Callable[[], Awaitable[bool]]
Connect = Callable[[str, dict[str, str]], Awaitable[ClientConnection]]


@dataclass
class SttEvent:
    """kind: session_begin | vad_start | vad_end | partial | final | error | other"""

    kind: str
    text: str = ""
    language: str | None = None
    fatal: bool = False
    message: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False)


_KINDS = {
    "session.begin": "session_begin",
    "vad.speech_start": "vad_start",
    "vad.speech_end": "vad_end",
    "transcript.partial": "partial",
    "transcript.final": "final",
    "error": "error",
}


def parse_stt_event(event: dict[str, Any]) -> SttEvent:
    kind = _KINDS.get(str(event.get("event")), "other")
    return SttEvent(
        kind=kind,
        text=str(event.get("text") or ""),
        language=event.get("language"),
        fatal=bool(event.get("is_fatal")),
        message=event.get("message"),
        raw=event,
    )


async def _default_connect(url: str, headers: dict[str, str]) -> ClientConnection:
    return await websockets.connect(url, additional_headers=headers)


class SttHandle:
    def __init__(
        self,
        *,
        url: str,
        headers: dict[str, str],
        on_event: OnEvent,
        connect: Connect = _default_connect,
        on_failed: Callable[[], Awaitable[None]] | None = None,
        max_reconnects: int = MAX_RECONNECTS,
        reconnect_delay: float = RECONNECT_DELAY_S,
        preroll_frames: int = PREROLL_FRAMES,
        on_drop: OnDrop | None = None,
    ):
        self._url = url
        self._on_drop = on_drop
        self._headers = headers
        self._on_event = on_event
        self._connect = connect
        self._on_failed = on_failed
        self._max_reconnects = max_reconnects
        self._reconnect_delay = reconnect_delay
        self._preroll: deque[str] = deque(maxlen=preroll_frames)
        self._conn: ClientConnection | None = None
        self._recv_task: asyncio.Task | None = None
        self._reconnect_task: asyncio.Task | None = None
        self._closed = False
        self._idle = False
        self.failed = False
        self.reconnects = 0

    async def start(self) -> None:
        self._conn = await self._connect(self._url, self._headers)
        self._recv_task = asyncio.create_task(self._recv_loop(self._conn))

    @property
    def connected(self) -> bool:
        return self._conn is not None

    async def send_audio(self, b64_audio: str) -> None:
        if self.failed:
            raise ConnectionError("Sarvam STT socket could not be re-established")
        if self._conn is None and self._idle:
            self._idle = False
            self._begin_reconnect(None)
        conn = self._conn
        if conn is not None:
            try:
                await conn.send(json.dumps({"event": "audio_input", "audio": b64_audio}))
                return
            except Exception:
                logger.debug("STT send failed, reconnecting", exc_info=True)
                self._begin_reconnect(conn)
        self._preroll.append(b64_audio)  # deque(maxlen) drops the oldest frame

    async def flush(self) -> None:
        """End of a hold-to-talk utterance. The browser stops sending audio on release, so
        the server would never hear the pause that ends an utterance: send it, then flush.
        In vad mode `flush` alone produces no final transcript; after the silence frames
        one arrives at once, so both are needed."""
        task = self._reconnect_task
        if self._conn is None and task is not None and not task.done():
            with contextlib.suppress(Exception):
                await asyncio.wait_for(asyncio.shield(task), FLUSH_RECONNECT_WAIT_S)
        conn = self._conn
        if conn is None:
            return
        try:
            for _ in range(FLUSH_SILENCE_FRAMES):
                await conn.send(json.dumps({"event": "audio_input", "audio": SILENCE_FRAME}))
            await conn.send(json.dumps({"event": "flush"}))
        except Exception:
            logger.debug("STT flush failed", exc_info=True)

    async def end(self) -> None:
        self._closed = True
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                await conn.send(json.dumps({"event": "end"}))
            except Exception:
                logger.debug("Sarvam STT socket already closed before end() could send")
        for task in (self._recv_task, self._reconnect_task):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        if conn is not None:
            with contextlib.suppress(Exception):
                await conn.close()

    # -------------------------------------------------------------- internals

    async def _recv_loop(self, conn: ClientConnection) -> None:
        idle = False
        try:
            async for raw in conn:
                try:
                    event = json.loads(raw)
                except (ValueError, TypeError):
                    continue
                if event.get("code") == IDLE_ERROR_CODE:
                    idle = True  # not a failure, so the session must not hear about it
                    continue
                await self._on_event(event)
        except websockets.ConnectionClosed:
            pass
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Sarvam STT receive loop failed")
        if self._closed:
            return
        if idle or getattr(conn, "close_code", None) == IDLE_CLOSE_CODE:
            # Nobody spoke for a minute. This is normal in hold-to-talk mode, so wait for
            # the next audio instead of reconnecting or switching provider.
            if self._conn is conn:
                self._conn = None
            self._idle = True
            return
        if self._on_drop is not None and await self._on_drop():
            return
        self._begin_reconnect(conn)

    def _begin_reconnect(self, dead: ClientConnection | None) -> None:
        if self._closed or self.failed:
            return
        if self._conn is dead:
            self._conn = None
        if self._reconnect_task is None or self._reconnect_task.done():
            self._reconnect_task = asyncio.create_task(self._reconnect())

    async def _reconnect(self) -> None:
        for attempt in range(1, self._max_reconnects + 1):
            await asyncio.sleep(self._reconnect_delay * attempt)
            if self._closed:
                return
            try:
                conn = await self._connect(self._url, self._headers)
            except Exception:
                logger.warning("STT reconnect attempt %d failed", attempt, exc_info=True)
                continue
            try:
                while self._preroll:
                    frame = self._preroll.popleft()
                    await conn.send(json.dumps({"event": "audio_input", "audio": frame}))
            except Exception:
                logger.warning("STT preroll replay failed", exc_info=True)
                with contextlib.suppress(Exception):
                    await conn.close()
                continue
            self._conn = conn
            self._recv_task = asyncio.create_task(self._recv_loop(conn))
            self.reconnects += 1
            return
        self.failed = True
        if self._on_failed is not None:
            await self._on_failed()


async def open_stt_socket(
    *,
    api_key: str,
    language: str,
    on_event: OnEvent,
    model: str,
    base_url: str = SARVAM_STT_WS_BASE,
    connect: Connect = _default_connect,
    on_failed: Callable[[], Awaitable[None]] | None = None,
    max_reconnects: int = MAX_RECONNECTS,
    reconnect_delay: float = RECONNECT_DELAY_S,
    on_drop: OnDrop | None = None,
    keyterms: str | None = None,
) -> SttHandle:
    params = {
        "model": model,
        "language_code": language,
        "stream_type": "fast",
        "mode": "transcribe",
        "encoding": "linear16",
        "sample_rate": "16000",
        "endpointing": "vad",
        "silence_duration_ms": "500",
        "threshold": "0.3",
    }
    if keyterms:
        params["keyterms"] = keyterms
    qs = urlencode(params)
    handle = SttHandle(
        url=f"{base_url}?{qs}",
        headers={"api-subscription-key": api_key},
        on_event=on_event,
        connect=connect,
        on_failed=on_failed,
        max_reconnects=max_reconnects,
        reconnect_delay=reconnect_delay,
        on_drop=on_drop,
    )
    await handle.start()
    return handle
