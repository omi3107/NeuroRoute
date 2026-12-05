"""API-level tests for POST /v1/infer: fake models + Docker DB (D25, D30, D31)."""

import asyncio
import json

import asyncpg
import pytest
from fastapi.testclient import TestClient

from neuroroute.cost import shadow_cost
from neuroroute.db.pool import Database
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from tests.conftest import DOWN_DB_URL, no_db_app, open_app


async def _fetch_one(url, sql, *args):
    conn = await asyncpg.connect(url)
    try:
        return await conn.fetchrow(sql, *args)
    finally:
        await conn.close()


LITE = "gemini-3.5-flash-lite"  # second opinion for gpt-oss answers (Gemma is not a checker, D60)


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


def test_text_gets_answer_from_small_model_and_trace_is_saved(config, db_url):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [FakeReply("Paris.", tokens_in=120, tokens_out=8)]})
    r = _post(
        open_app(config, reg, Database(db_url)),
        {"app_id": "support_bot", "text": " Capital of France? "},
    )

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "Paris."
    assert 0 <= body["confidence"] <= 1
    assert body["low_confidence"] is False

    trace = body["trace"]
    assert trace["profile"]["difficulty"] == "easy"
    assert [n["type"] for n in trace["plans"][0]["nodes"]] == ["generate", "check"]
    gen, check = trace["steps"]
    expected_cost = shadow_cost(config, small, 120, 8).usd
    assert (gen["type"], gen["model_id"], gen["provider"]) == ("generate", small, "fake")
    assert (gen["tokens_in"], gen["tokens_out"]) == (120, 8)
    assert gen["cost_usd_est"] == pytest.approx(expected_cost)
    assert gen["ms"] >= 0 and gen["error"] is None
    assert check["type"] == "check" and check["error"] is None
    assert trace["totals"]["tokens"] == {"in": 120, "out": 8}
    assert trace["totals"]["cost_usd_est"] == pytest.approx(expected_cost)

    req_row = asyncio.run(
        _fetch_one(db_url, "SELECT * FROM requests WHERE id = $1::uuid", body["request_id"])
    )
    assert req_row["app_id"] == "support_bot"
    assert req_row["input_text"] == "Capital of France?"
    assert req_row["answer"] == "Paris." and req_row["status"] == "ok"
    assert (req_row["tokens_in"], req_row["tokens_out"]) == (120, 8)

    tr_row = asyncio.run(
        _fetch_one(db_url, "SELECT * FROM traces WHERE request_id = $1::uuid", body["request_id"])
    )
    saved_steps = json.loads(tr_row["steps"])
    assert saved_steps[0]["tokens_in"] == 120
    assert saved_steps[0]["cost_usd_est"] == pytest.approx(expected_cost)
    assert "ms" in saved_steps[0]
    assert json.loads(tr_row["profile"])["task"] == "qa"


def test_all_models_failing_is_502_and_trace_still_saved(config, db_url):
    from neuroroute.providers.base import Timeout

    reg = fake_registry(config, default=Timeout("too slow"))
    # CRAG off: with it on, weak docs for "hi" end in a fixed "not in my knowledge"
    # reply that needs no model (D42), which is not the path under test here.
    cfg = config.model_copy(update={"rag": config.rag.model_copy(update={"crag": False})})
    r = _post(open_app(cfg, reg, Database(db_url)), {"app_id": "support_bot", "text": "hi"})

    assert r.status_code == 502
    row = asyncio.run(
        _fetch_one(
            db_url, "SELECT status FROM requests WHERE id = $1::uuid", r.json()["request_id"]
        )
    )
    assert row["status"] == "error"


@pytest.mark.parametrize("text", ["", "   \n\t "])
def test_empty_text_is_rejected(config, registry, text):
    r = _post(no_db_app(config, registry), {"app_id": "support_bot", "text": text})
    assert r.status_code == 422
    assert "empty" in r.json()["detail"]


def test_missing_text_is_rejected(config, registry):
    r = _post(no_db_app(config, registry), {"app_id": "support_bot"})
    assert r.status_code == 422


@pytest.mark.parametrize("field", ["code"])
def test_non_text_inputs_not_supported_yet(config, registry, field):
    body = {"app_id": "support_bot", "text": "hi", field: "something"}
    r = _post(no_db_app(config, registry), body)
    assert r.status_code == 422
    assert "not supported yet" in r.json()["detail"]


def test_unknown_app_is_rejected(config, registry):
    r = _post(no_db_app(config, registry), {"app_id": "nope", "text": "hi"})
    assert r.status_code == 422
    assert "unknown app_id" in r.json()["detail"]


def test_db_down_still_answers(config, registry):
    r = _post(
        open_app(config, registry, Database(DOWN_DB_URL)),
        {"app_id": "ar_assistant", "text": "hi"},
    )
    assert r.status_code == 200
    assert r.json()["answer"] == "ok"


def test_pii_is_masked_for_model_and_saved_trace(config, db_url):
    small = config.tiers["small"]
    reg = fake_registry(config)
    text = "I am Ravi, email ravi@example.com, phone +91 98765 43210. Is my refund done?"
    r = _post(open_app(config, reg, Database(db_url)), {"app_id": "support_bot", "text": text})

    assert r.status_code == 200
    masked = "I am Ravi, email [EMAIL], phone [PHONE]. Is my refund done?"
    sent = reg.model(small).calls[0][-1].content
    assert sent == masked

    norm = r.json()["trace"]["normalized"]
    assert norm == {
        "app_id": "support_bot",
        "text": masked,
        "input_types": ["text"],
        "length": len(text),
        "lang": "en",
        "has_pii": True,
        "has_image": False,
        "image": None,
        "has_audio": False,
        "audio": None,
        "has_doc": False,
        "document": None,
    }

    rid = r.json()["request_id"]
    req_row = asyncio.run(_fetch_one(db_url, "SELECT * FROM requests WHERE id = $1::uuid", rid))
    tr_row = asyncio.run(
        _fetch_one(db_url, "SELECT * FROM traces WHERE request_id = $1::uuid", rid)
    )
    assert req_row["input_text"] == masked
    assert json.loads(tr_row["normalized"]) == norm
    saved = req_row["input_text"] + tr_row["normalized"] + tr_row["steps"]
    assert "ravi@example.com" not in saved and "98765" not in saved


def test_over_long_text_is_413(config, registry):
    body = {"app_id": "support_bot", "text": "a" * (config.limits.text_chars + 1)}
    r = _post(no_db_app(config, registry), body)
    assert r.status_code == 413
    assert "too long" in r.json()["detail"]


def test_easy_and_hard_prompts_hit_different_tiers(config, registry):
    small, large = config.tiers["small"], config.tiers["large"]
    # LITE = the second opinion on the hard (gpt-oss) answer, agrees (D60).
    reg = fake_registry(
        config, {small: ["small answer"], LITE: ["large answer"], large: ["large answer"]}
    )
    app = no_db_app(config, reg)
    hard_text = (
        "Design a scalable architecture for a chat app and evaluate the trade-offs "
        "of each database option in detail."
    )
    with TestClient(app) as client:
        easy = client.post(
            "/v1/infer", json={"app_id": "support_bot", "text": "Capital of France?"}
        )
        hard = client.post("/v1/infer", json={"app_id": "support_bot", "text": hard_text})

    assert easy.json()["answer"] == "small answer"
    assert hard.json()["answer"] == "large answer"
    assert easy.json()["trace"]["steps"][0]["model_id"] == small
    assert hard.json()["trace"]["steps"][0]["model_id"] == large
    assert hard.json()["trace"]["plans"][0]["nodes"][0]["tier"] == "large"


MEDIUM_TEXT = "Compare cats and dogs as pets, pros and cons"


def test_agreeing_models_give_high_reliability_score(config):
    medium = config.tiers["medium"]
    reg = fake_registry(config, {medium: ["Dogs"], LITE: ["dogs."]})
    r = _post(
        no_db_app(config, reg),
        {"app_id": "ar_assistant", "text": MEDIUM_TEXT},
    )

    body = r.json()
    assert body["confidence"] == 1.0 and body["low_confidence"] is False
    assert "reliability score" in body["confidence_note"]
    assert "not a probability" in body["confidence_note"]
    check = body["trace"]["steps"][-1]
    assert check["output"]["kind"] == "reliability_score"
    assert check["model_id"] == LITE  # second opinion from the other family
    assert check["cost_usd_est"] > 0  # the extra call is priced in the trace


def test_disagreement_escalates_to_bigger_tier_then_stops(config):
    medium, small, large = (config.tiers[t] for t in ("medium", "small", "large"))
    # plan 0: medium "Dogs" vs flash-lite 2nd opinion "Cats" -> disagree
    # plan 1: large "Cats" vs flash-lite 2nd opinion "Cats" -> agree -> stop
    reg = fake_registry(config, {medium: ["Dogs"], LITE: ["Cats", "Cats"], large: ["Cats"]})
    r = _post(
        no_db_app(config, reg),
        {"app_id": "ar_assistant", "text": MEDIUM_TEXT},
    )

    body = r.json()
    trace = body["trace"]
    assert body["answer"] == "Cats"
    assert body["confidence"] == 1.0 and body["low_confidence"] is False
    assert [p["nodes"][0]["tier"] for p in trace["plans"]] == ["medium", "large"]
    first_check = next(s for s in trace["steps"] if s["type"] == "check")
    assert first_check["output"]["failed_signal"] == "disagreement"
    (esc,) = trace["escalations"]
    assert esc["failed_signal"] == "disagreement"
    assert "bigger model medium → large" in esc["reason"]
    assert trace["stop"]["kind"] == "stop"


def test_budget_exhausted_returns_best_answer_low_confidence(config):
    medium, small, large = (config.tiers[t] for t in ("medium", "small", "large"))
    # The models disagree; a tiny caller budget stops after the first plan.
    reg = fake_registry(
        config, {medium: ["Dogs"], small: ["Cats"], large: ["Birds"]}, default="Fish"
    )
    body = {"app_id": "ar_assistant", "text": MEDIUM_TEXT, "budget": {"max_cost_usd": 1e-9}}
    r = _post(no_db_app(config, reg), body)

    out = r.json()
    assert r.status_code == 200
    assert out["answer"] == "Dogs"  # best (only) answer so far
    assert out["low_confidence"] is True
    assert out["trace"]["stop"]["kind"] == "budget_stop"
    assert len(out["trace"]["plans"]) == 1


def test_loop_always_terminates_at_step_limit(config):
    # The second opinion never agrees, and the budget is huge: only the limits stop it.
    reg = fake_registry(config, {LITE: ["Cats"] * 20}, default="Dogs")
    budget = {"max_cost_usd": 10, "max_ms": 600000}
    body = {"app_id": "ar_assistant", "text": MEDIUM_TEXT, "budget": budget}
    out = _post(no_db_app(config, reg), body).json()

    assert out["low_confidence"] is True
    assert len(out["trace"]["plans"]) <= config.auto_budget.max_steps
    assert out["trace"]["stop"]["kind"] in ("stop", "budget_stop")


def test_high_risk_plan_includes_verify_by_other_family(config):
    small, medium, large = (config.tiers[t] for t in ("small", "medium", "large"))
    reg = fake_registry(
        config,
        {
            small: ["Paracetamol is generally considered safe in pregnancy at normal doses."],
            large: ["SCORE: 9\nREASON: matches standard guidance."],
            medium: ["Yes, at normal doses paracetamol is considered safe."],
        },
        default="YES",
    )
    text = "Can I take paracetamol 650 mg with fever while pregnant?"
    r = _post(no_db_app(config, reg), {"app_id": "support_bot", "text": text})

    body = r.json()
    nodes = [n["type"] for n in body["trace"]["plans"][0]["nodes"]]
    assert nodes == ["generate", "verify", "check"]
    verify = next(s for s in body["trace"]["steps"] if s["type"] == "verify")
    assert verify["model_id"] == large  # gen was gemini -> grader is gpt-oss
    assert verify["output"]["score"] == 0.9
    check = next(s for s in body["trace"]["steps"] if s["type"] == "check")
    assert check["output"]["signals"] == {"verifier": 0.9, "agreement": 1.0}
    assert check["output"]["details"]["compare"] == "llm_same_meaning"
    assert body["low_confidence"] is False and len(body["trace"]["plans"]) == 1
