"""SSE stream endpoint (T-01.08): order, final == non-stream response, errors, CORS."""

import json

import pytest
from fastapi.testclient import TestClient

from neuroroute.config import EstimatorConfig, Secrets
from neuroroute.providers.base import Timeout
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

MEDIUM_TEXT = "Compare cats and dogs as pets, pros and cons"


def _events(app, body) -> tuple[int, str, list[tuple[str, dict]]]:
    """POST to the stream and parse the SSE frames into (event, data) pairs."""
    events: list[tuple[str, dict]] = []
    with TestClient(app) as client, client.stream("POST", "/v1/infer/stream", json=body) as r:
        status, ctype = r.status_code, r.headers.get("content-type", "")
        raw = "".join(r.iter_text())
    for frame in raw.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in frame.splitlines()
            if ": " in line and not line.startswith(":")
        )
        if "event" in fields:
            events.append((fields["event"], json.loads(fields["data"])))
    return status, ctype, events


def _strip_volatile(response: dict) -> dict:
    """request_id and timings differ between two runs; everything else must match."""
    r = json.loads(json.dumps(response))
    r.pop("request_id")
    r["trace"]["totals"].pop("ms")
    for step in r["trace"]["steps"]:
        step.pop("ms")
    return r


def _app(config, scripts=None, **kw):
    return no_db_app(config, fake_registry(config, scripts, **kw))


def test_events_in_order_and_end_with_final(config):
    status, ctype, events = _events(_app(config), {"app_id": "ar_assistant", "text": "hi"})
    assert status == 200 and ctype.startswith("text/event-stream")
    names = [e for e, _ in events]
    assert names == [
        "app",
        "normalized",
        "profile",
        "plan",
        "node_start",
        "node_end",
        "node_start",
        "node_end",
        "confidence",
        "final",
    ]
    assert events[0][1]["app_id"] == "ar_assistant"
    assert events[4][1]["id"] == "generate" and events[5][1]["node_id"] == "generate"


def test_escalation_events_and_final_payload(config):
    medium, small, large = (config.tiers[t] for t in ("medium", "small", "large"))
    lite = "gemini-3.5-flash-lite"  # second opinion for gpt-oss answers (D60)
    scripts = {medium: ["Dogs"], lite: ["Cats", "Cats"], large: ["Cats"]}
    _, _, events = _events(_app(config, scripts), {"app_id": "ar_assistant", "text": MEDIUM_TEXT})

    names = [e for e, _ in events]
    assert names.count("plan") == 2 and names.count("confidence") == 2
    esc_i, final_i = names.index("escalate"), names.index("final")
    assert (
        names.index("confidence") < esc_i < names.index("plan", esc_i) < final_i == len(names) - 1
    )
    final = events[-1][1]
    assert final["answer"] == "Cats"
    # Payloads are the trace objects: escalate == trace.escalations[0], plans match.
    assert events[esc_i][1] == final["trace"]["escalations"][0]
    plans = [d for e, d in events if e == "plan"]
    assert plans == final["trace"]["plans"]
    node_ends = [d for e, d in events if e == "node_end"]
    assert node_ends == final["trace"]["steps"]


def test_final_equals_non_stream_response(config):
    medium, small, large = (config.tiers[t] for t in ("medium", "small", "large"))
    lite = "gemini-3.5-flash-lite"  # second opinion for gpt-oss answers (D60)
    scripts = {medium: ["Dogs"], lite: ["Cats", "Cats"], large: ["Cats"]}
    body = {"app_id": "ar_assistant", "text": MEDIUM_TEXT}
    _, _, events = _events(_app(config, scripts), body)
    with TestClient(_app(config, scripts)) as client:
        plain = client.post("/v1/infer", json=body).json()

    assert events[-1][0] == "final"
    assert _strip_volatile(events[-1][1]) == _strip_volatile(plain)


def test_judge_step_is_streamed_as_node_end(config):
    unsure = config.model_copy(update={"estimator": EstimatorConfig(unsure_below=0.95)})
    _, _, events = _events(_app(unsure, default="{bad"), {"app_id": "ar_assistant", "text": "hi"})
    assert events[2][0] == "node_end" and events[2][1]["type"] == "judge"
    assert events[3][0] == "profile"


def test_all_models_failing_ends_with_error_event(config):
    _, _, events = _events(
        _app(config, default=Timeout("slow")), {"app_id": "ar_assistant", "text": "hi"}
    )
    assert events[-1][0] == "error"
    assert "request_id" in events[-1][1] and "slow" in events[-1][1]["detail"]
    assert "final" not in [e for e, _ in events]


@pytest.mark.parametrize(
    ("body", "status", "says"),
    [
        ({"app_id": "ar_assistant", "text": "  "}, 422, "empty"),
        ({"app_id": "nope", "text": "hi"}, 422, "unknown app_id"),
        ({"app_id": "ar_assistant", "text": "hi", "code": "x"}, 422, "not supported yet"),
        ({"app_id": "ar_assistant", "text": "hi", "image": "x"}, 422, "image"),
    ],
)
def test_bad_input_is_plain_4xx_not_a_stream(config, body, status, says):
    with TestClient(_app(config)) as client:
        r = client.post("/v1/infer/stream", json=body)
    assert r.status_code == status
    assert says in r.json()["detail"]


def test_stream_allowed_for_configured_origin_only(config):
    secrets = Secrets(_env_file=None, cors_origins="https://app.example.com")
    app = no_db_app(config, fake_registry(config), secrets)
    body = {"app_id": "ar_assistant", "text": "hi"}
    with TestClient(app) as client:
        ok = client.post(
            "/v1/infer/stream", json=body, headers={"Origin": "https://app.example.com"}
        )
        bad = client.post(
            "/v1/infer/stream", json=body, headers={"Origin": "https://evil.example.com"}
        )
        pre = client.options(
            "/v1/infer/stream",
            headers={
                "Origin": "https://app.example.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
    assert ok.headers.get("access-control-allow-origin") == "https://app.example.com"
    assert "access-control-allow-origin" not in bad.headers
    assert pre.status_code == 200
