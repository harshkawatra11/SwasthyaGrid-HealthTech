"""Contract probes against the live Sarvam API. A full run costs a few rupees.

Run from backend/:
    python scripts/probe_sarvam.py              P1 to P7, at the same time
    python scripts/probe_sarvam.py P2 P5        only the named probes
    python scripts/probe_sarvam.py P8 page.jpg  read a photo of a register page

Each probe prints one PASS or FAIL line. Trimmed evidence goes to
docs/probes/fixtures/2026-12. The API key is read from settings and never printed.
"""

import array
import asyncio
import base64
import json
import sys
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings
from app.tools.schemas import TOOL_SCHEMAS
from app.voice.wav import parse_wav_header

BACKEND = Path(__file__).resolve().parents[1]
FIXTURES = BACKEND.parent / "docs" / "probes" / "fixtures" / "2026-12"
SAMPLES = BACKEND / ".runtime" / "voice-samples"
API = "https://api.sarvam.ai"
STT_WS = "wss://api.sarvam.ai/speech-to-text-realtime/ws"
TTS_WS = "wss://api.sarvam.ai/text-to-speech/ws"

QUESTION = "How many facilities are critical in Kota district?"
REGISTER_LINE = "Paracetamol के 120 strip आए, 30 दिए"
GREETING = "नमस्ते। मैं SwasthyaGrid control room से बोल रही हूँ। Kota में ORS का stock कम है।"
VOICES = ("simran_enhi_customer", "ishita_enhi_customer", "simran_hi_assistant")
KEYTERMS = ["Paracetamol", "ORS", "Metformin", "Anti-Snake Venom", "strip", "sachet", "Kota", "PHC"]
FRAME_BYTES = 3200  # 100 ms at 16 kHz, mono, 16 bit


def _key() -> str:
    key = get_settings().sarvam_api_key
    if not key:
        sys.exit("SARVAM_API_KEY is not set")
    return key


def _headers() -> dict[str, str]:
    return {"api-subscription-key": _key()}


def _save(name: str, value: object) -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    (FIXTURES / name).write_text(text[:20000] + "\n", encoding="utf-8")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=API, headers=_headers(), timeout=60.0)


# ------------------------------------------------------------------- chat


async def p1_models() -> str:
    async with _client() as http:
        res = await http.get("/v2/models")
    assert res.status_code == 200, f"{res.status_code} {res.text[:200]}"
    ids = [m.get("id") for m in res.json().get("data", [])]
    _save("models.json", ids)
    missing = {"sarvam-105b-conversations", "sarvam-105b", "gemma4"} - set(ids)
    assert not missing, f"missing {sorted(missing)}; listed {ids}"
    return f"{len(ids)} models listed"


async def _stream_with_tools(model: str, fixture: str) -> str:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": QUESTION}],
        "tools": TOOL_SCHEMAS,
        "tool_choice": "auto",
        "max_tokens": 300,
        "temperature": 0.3,
        "stream": True,
    }
    started, first, lines, name, args, done = time.perf_counter(), None, [], "", "", False
    async with _client() as http, http.stream("POST", "/v2/chat/completions", json=body) as res:
        assert res.status_code == 200, f"{res.status_code} {(await res.aread()).decode()[:300]}"
        async for line in res.aiter_lines():
            lines.append(line)
            if line.strip() == "data: [DONE]":
                done = True
            elif line.startswith("data:"):
                choices = json.loads(line[5:]).get("choices") or []
                delta = (choices[0].get("delta") or {}) if choices else {}
                if first is None and (delta.get("content") or delta.get("tool_calls")):
                    first = time.perf_counter() - started
                for call in delta.get("tool_calls") or []:
                    name += (call.get("function") or {}).get("name") or ""
                    args += (call.get("function") or {}).get("arguments") or ""
    _save(fixture, "\n".join(lines[:30]))
    known = {t["function"]["name"] for t in TOOL_SCHEMAS}
    assert name in known, f"no known tool was called (got {name!r})"
    return f"tool {name} {args}, first delta {first:.2f}s, total {time.perf_counter() - started:.2f}s, [DONE] {done}"


async def p2_voice_chat() -> str:
    return await _stream_with_tools(get_settings().sarvam_chat_model, "chat_conversations_tools.txt")


async def p4_fallback_chat() -> str:
    return await _stream_with_tools(get_settings().sarvam_fallback_model, "chat_fallback_tools.txt")


async def p3_agent_chat() -> str:
    s = get_settings()
    messages: list[dict] = [{"role": "user", "content": QUESTION}]
    body = {
        "model": s.sarvam_agent_model,
        "tools": TOOL_SCHEMAS,
        "tool_choice": "auto",
        "max_tokens": 1200,
        "temperature": 0.2,
        "reasoning_effort": s.sarvam_agent_reasoning_effort,
    }
    async with _client() as http:
        t0 = time.perf_counter()
        first = await http.post("/v2/chat/completions", json={**body, "messages": messages})
        assert first.status_code == 200, f"first call {first.status_code} {first.text[:300]}"
        message = first.json()["choices"][0]["message"]
        calls = message.get("tool_calls")
        assert calls, f"no tool call: {str(message)[:300]}"
        t1 = time.perf_counter()
        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": calls})
        for call in calls:
            result = json.dumps({"district": "Kota", "critical": 2, "facilities": 8})
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result})
        second = await http.post("/v2/chat/completions", json={**body, "messages": messages})
        t2 = time.perf_counter()
    _save("chat_agent.json", [first.json(), second.json() if second.status_code == 200 else second.text])
    assert second.status_code == 200, f"second call {second.status_code} {second.text[:300]}"
    choice = second.json()["choices"][0]
    assert choice["message"].get("content"), f"empty answer, finish {choice.get('finish_reason')}"
    tool = calls[0]["function"]["name"]
    return f"tool {tool} in {t1 - t0:.2f}s, answer in {t2 - t1:.2f}s: {choice['message']['content'][:80]!r}"


# ----------------------------------------------------------------- speech


async def _tts(model: str, speaker: str, text: str, rate: int = 24000) -> bytes:
    body = {
        "text": text,
        "language_code": "hi-IN",
        "speaker": speaker,
        "model": model,
        "pace": 1.05,
        "speech_sample_rate": rate,
        "output_audio_codec": "wav",
    }
    async with _client() as http:
        res = await http.post("/text-to-speech", json=body)
    assert res.status_code == 200, f"{model} {speaker}: {res.status_code} {res.text[:300]}"
    return base64.b64decode(res.json()["audios"][0])


def _to_16k(pcm: bytes, rate: int) -> bytes:
    if rate == 16000:
        return pcm
    src = array.array("h", pcm[: len(pcm) // 2 * 2])
    n = int(len(src) * 16000 / rate)
    return array.array("h", (src[min(len(src) - 1, int(i * rate / 16000))] for i in range(n))).tobytes()


async def _transcribe(pcm: bytes, ending: str, model: str, keyterms: bool) -> dict:
    params = {
        "model": model,
        "language_code": "auto",
        "stream_type": "fast",
        "mode": "transcribe",
        "encoding": "linear16",
        "sample_rate": "16000",
        "endpointing": "vad",
        "silence_duration_ms": "500",
        "threshold": "0.3",
    }
    if keyterms:
        params["keyterms"] = json.dumps(KEYTERMS)
    silence = base64.b64encode(b"\x00" * FRAME_BYTES).decode()
    events: list[dict] = []
    out: dict = {"ending": ending, "model": model, "keyterms": keyterms, "final": None}
    try:
        async with websockets.connect(f"{STT_WS}?{urlencode(params)}", additional_headers=_headers()) as ws:

            async def read() -> None:
                async for raw in ws:
                    event = json.loads(raw)
                    events.append(event)
                    if event.get("event") == "transcript.final" and event.get("text"):
                        return

            reader = asyncio.create_task(read())
            for i in range(0, len(pcm), FRAME_BYTES):
                audio = base64.b64encode(pcm[i : i + FRAME_BYTES]).decode()
                await ws.send(json.dumps({"event": "audio_input", "audio": audio}))
                await asyncio.sleep(0.1)
            released = time.perf_counter()
            if ending == "silence":
                for _ in range(10):
                    await ws.send(json.dumps({"event": "audio_input", "audio": silence}))
                    await asyncio.sleep(0.1)
            elif ending == "burst":
                for _ in range(8):
                    await ws.send(json.dumps({"event": "audio_input", "audio": silence}))
            if ending != "silence":
                await ws.send(json.dumps({"event": "flush"}))
            try:
                await asyncio.wait_for(reader, 6)
                out["seconds_after_release"] = round(time.perf_counter() - released, 2)
            except TimeoutError:
                out["note"] = "no final within 6 s"
    except websockets.WebSocketException as exc:
        out["note"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    out["events"] = events[:12]
    finals = [e["text"] for e in events if e.get("event") == "transcript.final" and e.get("text")]
    out["final"] = " ".join(finals) or None
    return out


async def p5_speech_to_text() -> str:
    s = get_settings()
    wav = parse_wav_header(await _tts("bulbul:v4-flash", "simran_enhi_customer", REGISTER_LINE, 16000))
    pcm = _to_16k(wav.pcm, wav.sample_rate_hz)
    runs = await asyncio.gather(
        _transcribe(pcm, "silence", s.sarvam_stt_model, True),
        _transcribe(pcm, "flush", s.sarvam_stt_model, True),
        _transcribe(pcm, "burst", s.sarvam_stt_model, True),
        _transcribe(pcm, "burst", s.sarvam_legacy_stt_model, False),
    )
    _save("stt_v4.json", runs)
    summary = "; ".join(
        f"{r['model']} {r['ending']}: {r['final'] or r.get('note')!r} ({r.get('seconds_after_release')}s)" for r in runs
    )
    good = [r for r in (runs[0], runs[2]) if r["final"] and "120" in r["final"] and "30" in r["final"]]
    assert len(good) == 2, summary
    return summary


async def _tts_socket(model: str, speaker: str) -> tuple[float | None, int, list[str]]:
    started, first, size, kinds = time.perf_counter(), None, 0, []
    url = f"{TTS_WS}?{urlencode({'model': model, 'send_completion_event': 'true'})}"
    async with websockets.connect(url, additional_headers=_headers()) as ws:
        config = {
            "language_code": "hi-IN",
            "speaker": speaker,
            "pace": 1.05,
            "temperature": 0.45,
            "speech_sample_rate": "24000",
            "output_audio_codec": "linear16",
            "min_buffer_size": 30,
            "max_chunk_length": 150,
        }
        await ws.send(json.dumps({"type": "config", "data": config}))
        await ws.send(json.dumps({"type": "text", "data": {"text": GREETING}}))
        await ws.send(json.dumps({"type": "flush"}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), 15))
            data = msg.get("data") or {}
            kinds.append(f"{msg.get('type')}:{data.get('event_type', '')}")
            if msg.get("type") == "audio":
                first = first or time.perf_counter() - started
                size += len(base64.b64decode(data["audio"]))
            elif msg.get("type") == "error":
                raise AssertionError(f"socket error {json.dumps(data)[:300]}")
            elif data.get("event_type") == "final":
                return first, size, kinds


async def p6_text_to_speech() -> str:
    s = get_settings()
    SAMPLES.mkdir(parents=True, exist_ok=True)

    async def sample(voice: str) -> str:
        try:
            (SAMPLES / f"{voice}.wav").write_bytes(await _tts(s.sarvam_tts_model, voice, GREETING))
            return f"{voice} ok"
        except AssertionError as exc:
            return f"{voice} FAILED ({exc})"

    socket, legacy, *samples = await asyncio.gather(
        _tts_socket(s.sarvam_tts_model, s.sarvam_speaker),
        _tts(s.sarvam_legacy_tts_model, s.sarvam_legacy_speaker, GREETING),
        *(sample(v) for v in VOICES),
    )
    first, size, kinds = socket
    _save("tts_v4.json", {"messages": kinds[:20], "bytes": size, "first_audio_s": first, "samples": samples})
    assert size and any(x.endswith(" ok") for x in samples), f"{samples}"
    return f"socket first audio {first:.2f}s, {size} bytes; legacy {len(legacy)} bytes; {', '.join(samples)}"


# ---------------------------------------------------------- decisions, scan

PRISM_DELIVERIES = [
    (
        "asv",
        ("Anti-Snake Venom (ASV) for PHC Bikaner-8. Projected stock-out in 1.5 days (3 lyophilised "
        "vials left, 2 per day). Anti-Snake Venom (ASV) is an emergency medicine. Delivery takes 51 minutes."),
    ),
    (
        "statin",
        ("Atorvastatin 10 mg for PHC Bikaner-2. Projected stock-out in 14 days (140 strips left, 10 per "
        "day). Not an emergency medicine. Delivery takes 40 minutes."),
    ),
]


async def p7_prism() -> str:
    """The app's own question, asked in both list orders. The urgent delivery must win both."""
    from app.services.triage_service import INSTRUCTIONS

    async with _client() as http:
        t0 = time.perf_counter()
        replies = await asyncio.gather(
            *(
                http.post(
                    "/v2/systemone",
                    json={
                        "model": "sarvam-prism",
                        "state": {"situation": "Medicine deliveries waiting for approval", "pending": 2},
                        "questions": {
                            "send_first": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": dict(order)}
                        },
                    },
                )
                for order in (PRISM_DELIVERIES, PRISM_DELIVERIES[::-1])
            )
        )
    for res in replies:
        assert res.status_code == 200, f"{res.status_code} {res.text[:300]}"
    _save("prism.json", [res.json() for res in replies])
    shares = [res.json()["answers"]["send_first"]["probabilities"]["asv"] for res in replies]
    assert min(shares) > 0.5, f"the routine delivery won: {shares}"
    return f"urgent delivery first: {shares[0]:.2f} and {shares[1]:.2f} reversed, {time.perf_counter() - t0:.2f}s"


async def p8_scan(path: str) -> str:
    try:
        from app.register.scan import INSTRUCTIONS, SCHEMA, image_type, to_lines
    except ImportError:
        sys.exit("P8 needs app/register/scan.py")
    data = Path(path).read_bytes()
    kind = image_type(data)
    assert kind, "use a JPEG or PNG"
    form = {
        "schema": json.dumps(SCHEMA),
        "language": "indic",
        "mode": "basic",
        "output_format": "json",
        "instructions": INSTRUCTIONS,
    }
    started = time.perf_counter()
    async with _client() as http:
        res = await http.post("/doc-ai/v1/job/extract", files=[("file", (kind[0], data, kind[1]))], data=form)
        assert res.status_code in (200, 201, 202), f"{res.status_code} {res.text[:300]}"
        job = res.json()["job_id"]
        state: dict = {}
        while time.perf_counter() - started < 120:
            await asyncio.sleep(3)
            state = (await http.get(f"/doc-ai/v1/job/{job}/status")).json()
            if str(state.get("status")).lower() in ("completed", "partially_completed", "failed", "rejected"):
                break
        res = await http.get(f"/doc-ai/v1/job/{job}/results")
    assert res.status_code == 200, f"status {state}, results {res.status_code} {res.text[:300]}"
    _save("doc_ai_register.json", res.json())
    for line in to_lines(res.json()):
        print(
            f"   {line.raw_span!r} -> {line.medicine_name}: received {line.received}, issued {line.issued}, "
            f"wasted {line.wasted}, confidence {line.confidence:.2f} {line.note or ''}"
        )
    return f"{state.get('status')} in {time.perf_counter() - started:.1f}s"


PROBES = {
    "P1": p1_models,
    "P2": p2_voice_chat,
    "P3": p3_agent_chat,
    "P4": p4_fallback_chat,
    "P5": p5_speech_to_text,
    "P6": p6_text_to_speech,
    "P7": p7_prism,
}


async def _report(name: str, probe) -> bool:
    try:
        print(f"{name} PASS {await probe}", flush=True)
        return True
    except Exception as exc:
        print(f"{name} FAIL {type(exc).__name__}: {str(exc)[:700]}", flush=True)
        return False


async def main(args: list[str]) -> int:
    _key()
    if args and args[0] == "P8":
        if len(args) != 2:
            sys.exit("usage: probe_sarvam.py P8 <photo>")
        return 0 if await _report("P8", p8_scan(args[1])) else 1
    names = args or list(PROBES)
    if any(n not in PROBES for n in names):
        sys.exit("usage: probe_sarvam.py [P1 ... P7] | P8 <photo>")
    results = await asyncio.gather(*(_report(n, PROBES[n]()) for n in names))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main(sys.argv[1:])))
