"""Input limits per type (T-05.03, D18): one API test per limit. Each must give a
clear 413 that names the input, its size and the max, and call no model or STT."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from neuroroute.providers.fakes import FakeSpeechToText
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app
from tests.test_audio_input import make_wav, needs_ffmpeg
from tests.test_document_input import make_docx, make_pdf

APP = "support_bot"


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _png(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.effect_noise((w, h), 64).convert("RGB").save(buf, "PNG")
    return buf.getvalue()


def _call(config, body, **limits):
    cfg = config.model_copy(update={"limits": config.limits.model_copy(update=limits)})
    stt = FakeSpeechToText()
    reg = fake_registry(cfg, speech_to_text=stt)
    with TestClient(no_db_app(cfg, reg)) as client:
        r = client.post("/v1/infer", json={"app_id": APP, **body})
    assert all(not reg.model(m.id).calls for m in cfg.models), "a model was called"
    assert stt.calls == [], "speech-to-text was called"
    return r


def _assert_413(r, *words):
    assert r.status_code == 413, r.text
    detail = r.json()["detail"]
    for w in words:
        assert w in detail, f"{w!r} not in {detail!r}"


def test_text_chars(config):
    r = _call(config, {"text": "a" * 101}, text_chars=100)
    _assert_413(r, "text too long", "101 characters", "max 100")


def test_text_at_limit_is_fine(config):
    cfg = config.model_copy(update={"limits": config.limits.model_copy(update={"text_chars": 100})})
    with TestClient(no_db_app(cfg, fake_registry(cfg))) as client:
        ok = client.post("/v1/infer", json={"app_id": APP, "text": "a" * 100})
    assert ok.status_code == 200


def test_image_mb(config):
    data = _png(400, 400)  # ~0.5 MB of noise
    r = _call(config, {"text": "what is this?", "image": _b64(data)}, image_mb=0.1)
    _assert_413(r, "image too large: 0.", "MB (max 0.1 MB)")


def test_document_mb(config):
    data = make_pdf(["Refund policy " * 200] * 3)
    r = _call(config, {"document": {"data": _b64(data), "filename": "p.pdf"}}, document_mb=0.001)
    _assert_413(r, "document too large: 0.0", "MB (max 0.001 MB)")


def test_document_pages(config):
    data = make_pdf(["page"] * 4)
    r = _call(config, {"document": {"data": _b64(data), "filename": "p.pdf"}}, document_pages=3)
    _assert_413(r, "4 pages", "max 3")


def test_document_tokens(config):
    data = make_docx("Plans", ["word " * 300])
    body = {"document": {"data": _b64(data), "filename": "d.docx"}}
    r = _call(config, body, document_tokens=50)
    _assert_413(r, "document too long", "tokens", "max 50")


def test_ocr_pages(config):
    data = make_pdf([""] * 4)  # scanned: no text layer
    r = _call(config, {"document": {"data": _b64(data), "filename": "s.pdf"}}, ocr_pages=3)
    _assert_413(r, "4 scanned pages", "max 3")


def test_audio_mb(config):
    r = _call(config, {"audio": _b64(b"\0" * 20_000)}, audio_mb=0.01)
    _assert_413(r, "audio too large: 0.02 MB", "(max 0.01 MB)")


@needs_ffmpeg
def test_audio_seconds(config):
    r = _call(config, {"audio": _b64(make_wav(2.0))}, audio_seconds=1)
    _assert_413(r, "audio too long (max 1 seconds)")


@pytest.mark.parametrize("field", ["text_chars", "image_mb", "audio_seconds", "document_mb"])
def test_limits_must_be_positive_in_config(tmp_path, field):
    import yaml

    from neuroroute.config import DEFAULT_CONFIG_PATH, ConfigError, load_config

    data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    data["limits"][field] = 0
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"limits.{field}"):
        load_config(p)
