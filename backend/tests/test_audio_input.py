"""Audio input (T-04.04): cleaner (ffmpeg -> 16 kHz mono WAV, duration limit) and
the API path (fake SpeechToText -> transcript becomes the request text). Fake
clients only (D25, D30). One constant app_id; the inputs vary."""

import base64
import io
import math
import shutil
import struct
import wave

import pytest
from fastapi.testclient import TestClient

from neuroroute.pipeline.audio_input import clean_audio
from neuroroute.pipeline.errors import InputError
from neuroroute.providers.base import ProviderError, Transcript
from neuroroute.providers.fakes import FakeSpeechToText
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

APP = "support_bot"
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def make_wav(seconds: float, rate: int = 44100, channels: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(int(seconds * rate)):
            v = int(8000 * math.sin(2 * math.pi * 440 * i / rate))
            frames += struct.pack("<h", v) * channels
        w.writeframes(bytes(frames))
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _limits(config, **kw):
    return config.limits.model_copy(update=kw) if kw else config.limits


# --- cleaner -------------------------------------------------------------------


@needs_ffmpeg
def test_audio_is_converted_to_16k_mono_wav(config):
    out = clean_audio(_b64(make_wav(2.0)), limits=_limits(config))
    with wave.open(io.BytesIO(out.wav)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    assert out.duration_s == pytest.approx(2.0, abs=0.1)
    assert out.source_format == "wav"


@needs_ffmpeg
def test_too_long_audio_is_413(config):
    with pytest.raises(InputError) as e:
        clean_audio(_b64(make_wav(3.0)), limits=_limits(config, audio_seconds=2))
    assert e.value.status_code == 413 and "audio too long (max 2 seconds)" in str(e.value)


@needs_ffmpeg
def test_not_audio_is_422(config):
    with pytest.raises(InputError) as e:
        clean_audio(_b64(b"this is not audio at all" * 50), limits=_limits(config))
    assert e.value.status_code == 422


def test_bad_base64_is_422(config):
    with pytest.raises(InputError) as e:
        clean_audio("%%%", limits=_limits(config))
    assert e.value.status_code == 422


def test_too_big_file_is_413(config):
    with pytest.raises(InputError) as e:
        clean_audio(_b64(b"x" * 300_000), limits=_limits(config, audio_mb=0.1))
    assert e.value.status_code == 413


# --- API (fake STT) --------------------------------------------------------------


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


def _reg(config, stt, **kw):
    return fake_registry(config, speech_to_text=stt, **kw)


@needs_ffmpeg
def test_audio_question_is_answered_via_transcript(config):
    small = config.tiers["small"]
    stt = FakeSpeechToText([Transcript("What is the capital of France?", language="en")])
    reg = _reg(config, stt, scripts={small: ["Paris."]})
    r = _post(no_db_app(config, reg), {"app_id": APP, "audio": _b64(make_wav(1.0))})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] == "Paris."

    norm = body["trace"]["normalized"]
    assert norm["input_types"] == ["audio"]
    assert norm["text"] == "What is the capital of France?"
    assert norm["has_audio"] is True
    audio = norm["audio"]
    assert audio["transcript"] == "What is the capital of France?"
    assert audio["audio_lang"] == "en"
    assert audio["duration_s"] == pytest.approx(1.0, abs=0.1)

    assert body["trace"]["profile"]["needs_audio"] is True
    stt_step = body["trace"]["steps"][0]
    assert stt_step["type"] == "stt" and stt_step["error"] is None
    assert stt_step["cost_usd_est"] > 0 and stt_step["model_id"] == config.speech_to_text.model
    assert body["trace"]["totals"]["cost_usd_est"] >= stt_step["cost_usd_est"]

    # STT got the converted 16 kHz mono WAV, not the raw upload
    (sent,) = stt.calls
    with wave.open(io.BytesIO(sent)) as w:
        assert (w.getframerate(), w.getnchannels()) == (16000, 1)
    assert reg.model(small).calls[0][-1].content == "What is the capital of France?"


@needs_ffmpeg
def test_text_and_audio_are_joined(config):
    stt = FakeSpeechToText([Transcript("my order is late", language="en")])
    r = _post(
        no_db_app(config, _reg(config, stt)),
        {"app_id": APP, "text": "Please help.", "audio": _b64(make_wav(1.0))},
    )
    assert r.status_code == 200, r.text
    norm = r.json()["trace"]["normalized"]
    assert norm["input_types"] == ["text", "audio"]
    assert "Please help." in norm["text"] and "my order is late" in norm["text"]


@needs_ffmpeg
def test_pii_in_transcript_is_masked(config):
    stt = FakeSpeechToText([Transcript("call me on 9876543210 please", language="en")])
    reg = _reg(config, stt)
    r = _post(no_db_app(config, reg), {"app_id": APP, "audio": _b64(make_wav(1.0))})
    norm = r.json()["trace"]["normalized"]
    assert "9876543210" not in str(norm) and "[PHONE]" in norm["text"]
    assert norm["has_pii"] is True


@needs_ffmpeg
def test_too_long_audio_through_api_is_413(config):
    cfg = config.model_copy(
        update={"limits": config.limits.model_copy(update={"audio_seconds": 1})}
    )
    stt = FakeSpeechToText()
    r = _post(no_db_app(cfg, _reg(cfg, stt)), {"app_id": APP, "audio": _b64(make_wav(2.0))})
    assert r.status_code == 413
    assert stt.calls == []  # never sent to the STT provider


@needs_ffmpeg
def test_silence_or_empty_transcript_is_422(config):
    stt = FakeSpeechToText([Transcript("   ", language=None)])
    r = _post(no_db_app(config, _reg(config, stt)), {"app_id": APP, "audio": _b64(make_wav(1.0))})
    assert r.status_code == 422 and "speech" in r.json()["detail"]


@needs_ffmpeg
def test_stt_failure_is_502(config):
    stt = FakeSpeechToText([ProviderError("groq down")])
    r = _post(no_db_app(config, _reg(config, stt)), {"app_id": APP, "audio": _b64(make_wav(1.0))})
    assert r.status_code == 502 and "speech-to-text" in r.json()["detail"]


def test_audio_is_no_longer_refused_as_not_supported(config):
    r = _post(
        no_db_app(config, _reg(config, FakeSpeechToText())),
        {"app_id": APP, "audio": "%%%"},
    )
    assert r.status_code == 422 and "not supported yet" not in r.json()["detail"]


def test_groq_whisper_sends_multipart_and_maps_language():
    import asyncio

    import httpx

    from neuroroute.providers.http_clients import GroqWhisper

    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.read()
        body = {"text": " Namaste ", "language": "hindi", "duration": 1.5}
        return httpx.Response(200, json=body)

    client = GroqWhisper("whisper-large-v3-turbo", "k", transport=httpx.MockTransport(handler))
    t = asyncio.run(client.transcribe(b"RIFFwav", "audio/wav"))
    assert seen["url"].endswith("/audio/transcriptions")
    assert b"whisper-large-v3-turbo" in seen["body"] and b"RIFFwav" in seen["body"]
    assert (t.text, t.language, t.duration_s) == ("Namaste", "hi", 1.5)


def test_groq_whisper_unknown_language_name_is_none():
    import asyncio

    import httpx

    from neuroroute.providers.http_clients import GroqWhisper

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"text": "Jambo", "language": "swahili"})

    client = GroqWhisper("whisper-large-v3-turbo", "k", transport=httpx.MockTransport(handler))
    assert asyncio.run(client.transcribe(b"RIFF")).language is None
