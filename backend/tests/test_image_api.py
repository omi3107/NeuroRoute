"""API + per-stage tests for image requests (T-04.01): normalizer dispatcher,
estimator flags, vision node, fake vision client (D25, D30). One constant app_id;
the inputs vary."""

import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from neuroroute.pipeline.estimator import rules_profile
from neuroroute.pipeline.normalizer import InputError, Normalizer
from neuroroute.pipeline.types import InferRequest
from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app, no_fallbacks

APP = "ar_assistant"
VISION = "gemini-3.6-flash"


def _jpeg_with_gps() -> str:
    img = Image.new("RGB", (300, 200), (200, 120, 40))
    exif = Image.Exif()
    exif.get_ifd(0x8825).update({1: "N", 2: (12.0, 58.0, 30.0)})
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes())
    return base64.b64encode(buf.getvalue()).decode()


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


# --- normalizer (dispatcher) -------------------------------------------------


def test_text_and_image_are_both_normalized(config):
    n = Normalizer(config).normalize(
        InferRequest(app_id=APP, text=" what is this? ", image=_jpeg_with_gps())
    )
    assert n.input_types == ["text", "image"]
    assert n.text == "what is this?"
    assert n.has_image and n.image.exif_removed
    assert n.image_data and Image.open(io.BytesIO(n.image_data)).getexif() == {}
    assert "image_data" not in n.model_dump()


def test_image_only_gets_a_default_question(config):
    n = Normalizer(config).normalize(InferRequest(app_id=APP, image=_jpeg_with_gps()))
    assert n.input_types == ["image"]
    assert n.text and n.length == 0


def test_nothing_given_is_rejected(config):
    with pytest.raises(InputError):
        Normalizer(config).normalize(InferRequest(app_id=APP))


# --- estimator ---------------------------------------------------------------


def test_image_sets_needs_vision_and_vision_qa(config):
    n = Normalizer(config).normalize(
        InferRequest(app_id=APP, text="what is this?", image=_jpeg_with_gps())
    )
    p = rules_profile(n, config)
    assert p.needs_vision and p.task == "vision_qa"
    assert any("image" in r for r in p.reasons)


# --- API ---------------------------------------------------------------------


def test_image_request_plans_vision_and_model_gets_clean_image(config):
    reg = fake_registry(config, {VISION: [FakeReply("A red pill bottle.", 500, 20)]})
    r = _post(
        no_db_app(config, reg), {"app_id": APP, "text": "What is this?", "image": _jpeg_with_gps()}
    )

    assert r.status_code == 200, r.text
    trace = r.json()["trace"]
    nodes = trace["plans"][0]["nodes"]
    assert [n["type"] for n in nodes][:2] == ["vision", "generate"]
    assert "vision" in nodes[1]["deps"]
    assert trace["normalized"]["image"]["exif_removed"] is True
    assert "image_data" not in trace["normalized"]

    vision = next(s for s in trace["steps"] if s["type"] == "vision")
    assert vision["model_id"] == VISION and vision["error"] is None
    assert vision["output"]["description"] == "A red pill bottle."
    assert (vision["tokens_in"], vision["tokens_out"]) == (500, 20)

    fake = reg.model(VISION)
    (sent,) = fake.images
    assert len(sent) == 1
    img = Image.open(io.BytesIO(sent[0].data))
    assert len(img.getexif()) == 0 and "exif" not in img.info

    # the answering model is told what the image showed
    gen_model = reg.model(next(s for s in trace["steps"] if s["type"] == "generate")["model_id"])
    system = gen_model.calls[0][0].content
    assert "A red pill bottle." in system


def test_vision_runs_in_parallel_with_retrieve(config, registry):
    from neuroroute.pipeline.planner import Planner

    n = Normalizer(config).normalize(
        InferRequest(app_id=APP, text="what does the guide say about this?", image=_jpeg_with_gps())
    )
    profile = rules_profile(n, config).model_copy(update={"needs_retrieval": True})
    plan = Planner(config).plan(profile, config.apps[APP], None)
    by_id = {node.id: node for node in plan.nodes}
    assert by_id["vision"].deps == [] and by_id["retrieve"].deps == []
    assert set(by_id["generate"].deps) == {"vision", "retrieve"}


def test_vision_failure_still_answers_and_says_so(config):
    config = no_fallbacks(config)
    reg = fake_registry(config, {VISION: [RateLimited("429")] * 3})
    r = _post(
        no_db_app(config, reg), {"app_id": APP, "text": "What is this?", "image": _jpeg_with_gps()}
    )
    assert r.status_code == 200
    steps = r.json()["trace"]["steps"]
    vision = next(s for s in steps if s["type"] == "vision")
    assert vision["error"] and "429" in vision["error"]
    gen = next(s for s in steps if s["type"] == "generate")
    system = reg.model(gen["model_id"]).calls[0][0].content
    assert "could not" in system.lower()


@pytest.mark.parametrize(
    "image",
    [
        "aGVsbG8=",  # "hello": not an image
        "%%%",  # not base64
        {"data": "x"},  # wrong JSON type
    ],
)
def test_wrong_image_is_422(config, registry, image):
    r = _post(no_db_app(config, registry), {"app_id": APP, "text": "hi", "image": image})
    assert r.status_code == 422


def test_gif_is_422(config, registry):
    buf = io.BytesIO()
    Image.new("RGB", (10, 10)).save(buf, "GIF")
    body = {"app_id": APP, "text": "hi", "image": base64.b64encode(buf.getvalue()).decode()}
    r = _post(no_db_app(config, registry), body)
    assert r.status_code == 422 and "GIF" in r.json()["detail"]


def test_vision_fallback_shares_one_time_budget(config):
    from neuroroute.pipeline.executor import VISION_TIMEOUT_S
    from neuroroute.providers.base import Timeout

    reg = fake_registry(config, {VISION: [Timeout("slow")]})
    seen = {}
    for mid in [m for m in config.fallbacks["vision"] if m != VISION]:
        client = reg.model(mid)
        orig = client.generate

        async def spy(messages, _orig=orig, _mid=mid, **kw):
            seen[_mid] = kw["timeout"]
            return await _orig(messages, **kw)

        client.generate = spy
    r = _post(no_db_app(config, reg), {"app_id": APP, "text": "What?", "image": _jpeg_with_gps()})
    assert r.status_code == 200
    (used,) = seen.values()  # first fallback answered
    assert 0 < used <= VISION_TIMEOUT_S
