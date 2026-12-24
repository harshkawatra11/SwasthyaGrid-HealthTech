"""Speech provider chain: the current Sarvam pair first, the previous pair second. No live sockets."""

import httpx
import pytest

from app.core.config import Settings
from app.voice import sarvam_stt, sarvam_tts
from app.voice.audio import AudioChunk
from app.voice.providers import (
    ChainStt,
    ChainTts,
    SpeechChain,
    SpeechHealth,
    should_failover,
)


class Rejected(Exception):
    """Shaped like websockets' InvalidStatus: the status hangs off `response`."""

    def __init__(self, status: int):
        super().__init__(str(status))
        self.response = type("R", (), {"status_code": status})()


def chain(key="s-key", clock=None):
    settings = Settings(_env_file=None, sarvam_api_key=key)
    health = SpeechHealth(clock=clock) if clock else SpeechHealth()
    return SpeechChain(settings, health=health)


def test_order_with_and_without_a_key():
    assert chain().candidates() == ["sarvam", "sarvam-legacy"]
    assert chain(key=None).configured is False


@pytest.mark.parametrize("status", [400, 404, 422, 429, 500, 503])
def test_failover_statuses(status):
    assert should_failover(Rejected(status))


@pytest.mark.parametrize("status", [401, 402, 403])
def test_a_bad_key_or_empty_credits_does_not_switch(status):
    assert not should_failover(Rejected(status))


def test_failover_on_connect_errors_but_not_on_bugs():
    assert should_failover(httpx.ConnectError("refused"))
    assert should_failover(ConnectionError("reset"))
    assert not should_failover(ValueError("a bug"))


def test_failed_provider_is_parked_for_60_seconds():
    now = [0.0]
    c = chain(clock=lambda: now[0])
    c.park("sarvam", "429")
    assert c.candidates() == ["sarvam-legacy"]
    now[0] = 59.0
    assert c.candidates() == ["sarvam-legacy"]
    now[0] = 60.0
    assert c.candidates() == ["sarvam", "sarvam-legacy"]


def test_every_provider_parked_still_offers_them():
    c = chain()
    c.park("sarvam", "x")
    c.park("sarvam-legacy", "x")
    assert c.candidates() == ["sarvam", "sarvam-legacy"]


# ---------------------------------------------------------------- speech to text


class FakeStt:
    def __init__(self):
        self.audio: list[str] = []
        self.ended = False

    async def send_audio(self, b64):
        self.audio.append(b64)

    async def flush(self):
        pass

    async def end(self):
        self.ended = True


async def _stt(monkeypatch, c, failures=None):
    opened: dict[str, dict] = {}

    names = {"saaras:v4": "sarvam", "saaras:v3-realtime": "sarvam-legacy"}

    async def open_socket(**kw):
        name = names[kw["model"]]
        if failures and name in failures:
            raise failures[name]
        opened[name] = {"handle": FakeStt(), **kw}
        return opened[name]["handle"]

    monkeypatch.setattr(sarvam_stt, "open_stt_socket", open_socket)
    events, switches = [], []

    async def on_event(ev):
        events.append(ev)

    async def on_failed():
        events.append("failed")

    async def on_switch():
        switches.append(True)

    handle = ChainStt(c, language="auto", on_event=on_event, on_failed=on_failed, on_switch=on_switch)
    await handle.start()
    return handle, opened, events, switches


@pytest.mark.anyio
async def test_stt_open_fails_over_on_429(monkeypatch):
    c = chain()
    handle, opened, _, _ = await _stt(monkeypatch, c, {"sarvam": Rejected(429)})
    assert handle.provider == "sarvam-legacy"
    assert opened["sarvam-legacy"]["language"] == "auto"
    assert c.health.is_parked("sarvam")


@pytest.mark.anyio
async def test_stt_close_before_first_transcript_switches_and_replays_audio(monkeypatch):
    handle, opened, _, switches = await _stt(monkeypatch, chain())
    await handle.send_audio("AAAA")
    assert await opened["sarvam"]["on_drop"]() is True
    assert handle.provider == "sarvam-legacy" and switches == [True]
    assert opened["sarvam"]["handle"].ended
    assert opened["sarvam-legacy"]["handle"].audio == ["AAAA"]


@pytest.mark.anyio
async def test_stt_never_switches_after_the_first_transcript(monkeypatch):
    handle, opened, events, _ = await _stt(monkeypatch, chain())
    await opened["sarvam"]["on_event"]({"event": "transcript.final", "text": "do sau"})
    assert await opened["sarvam"]["on_drop"]() is False  # the provider reconnects itself
    assert handle.provider == "sarvam" and "sarvam-legacy" not in opened
    assert events[-1].text == "do sau"


@pytest.mark.anyio
async def test_single_provider_reports_failure(monkeypatch):
    handle, opened, events, _ = await _stt(monkeypatch, chain())
    handle._tried.add("sarvam-legacy")
    assert await opened["sarvam"]["on_drop"]() is False
    await opened["sarvam"]["on_failed"]()
    assert events == ["failed"] and handle.provider == "sarvam"


@pytest.mark.anyio
async def test_stt_non_fatal_error_neither_switches_nor_reaches_the_session(monkeypatch):
    handle, opened, events, switches = await _stt(monkeypatch, chain())
    await opened["sarvam"]["on_event"]({"event": "error", "is_fatal": False, "message": "slow down"})
    assert handle.provider == "sarvam" and "sarvam-legacy" not in opened
    assert events == [] and switches == []


# ---------------------------------------------------------------- text to speech


class FakeStream:
    mode = "ws"

    def __init__(self, name, *, fail: Exception | None = None, fail_after: int = 0):
        self.name, self.fail, self.fail_after = name, fail, fail_after
        self.said: list[str] = []
        self.on_failure = None
        self.on_audio = None
        self.cancelled = 0

    def voice_for(self, language):
        return self.name

    async def begin_turn(self, language, on_audio):
        self.on_audio = on_audio

    async def say(self, sentence):
        self.said.append(sentence)
        if self.fail is not None and len(self.said) > self.fail_after:
            self.on_failure(self.fail)
        else:
            await self.on_audio(AudioChunk(self.name, "wav", 24000, 0))

    async def end_turn(self):
        pass

    async def cancel_turn(self):
        self.cancelled += 1

    async def close(self):
        pass


async def _speak(streams, sentences):
    c = chain()
    tts = ChainTts(c, build=streams.__getitem__)
    heard: list[str] = []

    async def on_audio(chunk):
        heard.append(chunk.b64)

    await tts.begin_turn("hi-IN", on_audio)
    for sentence in sentences:
        await tts.say(sentence)
    await tts.end_turn()
    return c, tts, heard


@pytest.mark.anyio
async def test_tts_replays_the_turn_on_the_legacy_tier_when_nothing_was_heard():
    streams = {"sarvam": FakeStream("sarvam", fail=sarvam_tts.SarvamTTSError(429, "busy")), "sarvam-legacy": FakeStream("sarvam-legacy")}
    c, tts, heard = await _speak(streams, ["One.", "Two."])
    assert streams["sarvam-legacy"].said == ["One.", "Two."]
    assert heard == ["sarvam-legacy", "sarvam-legacy"]
    assert tts.served == "sarvam-legacy" and tts.served_label == "Sarvam Bulbul v3"
    assert c.health.is_parked("sarvam")


@pytest.mark.anyio
async def test_tts_does_not_switch_after_the_first_audio_chunk():
    streams = {
        "sarvam": FakeStream("sarvam", fail=sarvam_tts.SarvamTTSError(503, "down"), fail_after=1),
        "sarvam-legacy": FakeStream("sarvam-legacy"),
    }
    c, tts, heard = await _speak(streams, ["One.", "Two."])
    assert streams["sarvam-legacy"].said == [] and heard == ["sarvam"]
    assert tts.served == "sarvam"
    assert c.health.is_parked("sarvam")  # the next turn starts on the legacy tier
