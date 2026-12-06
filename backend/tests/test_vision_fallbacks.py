"""Vision + scanned-PDF OCR against the D67 fallback chain (Gemini -> NVIDIA NIM
-> Cloudflare -> OpenRouter :free). Fake clients only (D25): no real calls."""

import asyncio
import base64

from fastapi.testclient import TestClient

from neuroroute.pipeline.executor import OCR_CONCURRENCY, vision_chain
from neuroroute.providers.base import ProviderError, RateLimited, Timeout
from neuroroute.providers.fakes import FakeModelClient
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app
from tests.test_document_input import make_pdf
from tests.test_image_api import _jpeg_with_gps

APP = "support_bot"
GEMINI = "gemini-3.6-flash"
NIM = "nvidia/nemotron-3.5-super-vl-120b-a12b"
CF = "@cf/mistralai/mistral-small-3.1-24b-instruct"
OR_FREE = "nvidia/nemotron-3.5-super-vl:free"


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


def _step(body, kind):
    return next(s for s in body["trace"]["steps"] if s["type"] == kind)


def _image_body():
    return {"app_id": APP, "text": "What is in this picture?", "image": _jpeg_with_gps()}


def test_chain_is_the_d67_order_and_all_take_images(config):
    chain = vision_chain(config, fake_registry(config))
    assert chain == [GEMINI, NIM, CF, OR_FREE]
    assert all(config.model(m).takes_images for m in chain)


def test_text_only_model_in_vision_list_never_gets_the_image(config):
    text_only = config.tiers["large"]
    assert not config.model(text_only).takes_images
    # model_copy skips the load-time check, like a config built in code
    cfg = config.model_copy(
        update={"fallbacks": {**config.fallbacks, "vision": [text_only, NIM, "no-such-model"]}}
    )
    assert text_only not in vision_chain(cfg, fake_registry(cfg))

    reg = fake_registry(cfg, {GEMINI: [Timeout("slow")], NIM: ["A cat."]}, default="Answer.")
    r = _post(no_db_app(cfg, reg), _image_body())
    assert r.status_code == 200, r.text
    assert reg.model(text_only).images == []
    assert _step(r.json(), "vision")["output"]["description"] == "A cat."


def test_gemini_fails_nim_gets_the_clean_image(config):
    reg = fake_registry(config, {GEMINI: [RateLimited("429")], NIM: ["A red bottle."]})
    r = _post(no_db_app(config, reg), _image_body())
    assert r.status_code == 200, r.text
    out = _step(r.json(), "vision")["output"]
    assert out["description"] == "A red bottle." and out["fallback_from"]
    (sent,) = reg.model(NIM).images
    assert sent[0].mime_type in ("image/jpeg", "image/png")
    assert b"GPS" not in sent[0].data and b"Exif" not in sent[0].data
    assert reg.model(CF).images == []  # stops at the first good answer


def test_cloudflare_rejecting_a_large_image_falls_to_openrouter(config):
    too_big = ProviderError("cloudflare: HTTP 413 request too large", provider="cloudflare")
    reg = fake_registry(
        config,
        {GEMINI: [Timeout("slow")], NIM: [RateLimited("429")], CF: [too_big], OR_FREE: ["A dog."]},
    )
    r = _post(no_db_app(config, reg), _image_body())
    assert r.status_code == 200, r.text
    out = _step(r.json(), "vision")["output"]
    assert out["description"] == "A dog."
    assert any("413" in e for e in out["fallback_from"])


def test_every_vision_model_failing_still_answers(config):
    scripts = {m: [RateLimited("429")] for m in (GEMINI, NIM, CF, OR_FREE)}
    reg = fake_registry(config, scripts, default="I could not see the image.")
    r = _post(no_db_app(config, reg), _image_body())
    assert r.status_code == 200
    step = _step(r.json(), "vision")
    assert step["error"].startswith("vision:") and step["output"]["description"] is None
    assert all(len(reg.model(m).images) == 1 for m in (GEMINI, NIM, CF, OR_FREE))


def _scan_body(pages: int):
    pdf = base64.b64encode(make_pdf([""] * pages)).decode()
    return {
        "app_id": APP,
        "text": "What does it say?",
        "document": {"data": pdf, "filename": "scan.pdf"},
    }


def test_ocr_page_falls_back_to_nim(config):
    reg = fake_registry(
        config, {GEMINI: [Timeout("slow")], NIM: ["Warranty: 2 years."]}, default="2 years [1]."
    )
    r = _post(no_db_app(config, reg), _scan_body(1))
    assert r.status_code == 200, r.text
    ocr = _step(r.json(), "doc_read")["output"]["ocr"]
    assert ocr["read"] == [1] and ocr["model_id"] == NIM and ocr["error"] is None
    assert reg.model(NIM).images[0][0].mime_type == "image/png"


def test_ocr_failure_keeps_every_models_error(config):
    scripts = {
        GEMINI: [RateLimited("gemini 429")],
        NIM: [Timeout("nim slow")],
        CF: [ProviderError("cf HTTP 413")],
        OR_FREE: [RateLimited("or 429")],
    }
    reg = fake_registry(config, scripts, default="Sorry, I could not read it.")
    r = _post(no_db_app(config, reg), _scan_body(1))
    assert r.status_code == 200, r.text
    err = _step(r.json(), "doc_read")["output"]["ocr"]["error"]
    assert all(s in err for s in ("gemini 429", "nim slow", "cf HTTP 413", "or 429"))


class _Counting(FakeModelClient):
    """Fake vision model that tracks how many calls run at once."""

    def __init__(self, model_id):
        super().__init__(model_id, default="page text")
        self.now = self.peak = 0

    async def generate(self, messages, **kw):
        self.now += 1
        self.peak = max(self.peak, self.now)
        try:
            await asyncio.sleep(0.01)
            return await super().generate(messages, **kw)
        finally:
            self.now -= 1


def test_ocr_never_runs_more_than_the_limit_at_once(config):
    reg = fake_registry(config)
    slow = _Counting(GEMINI)
    reg._models[GEMINI] = slow
    r = _post(no_db_app(config, reg), _scan_body(8))
    assert r.status_code == 200, r.text
    assert _step(r.json(), "doc_read")["output"]["ocr"]["read"] == list(range(1, 9))
    assert slow.peak == OCR_CONCURRENCY
