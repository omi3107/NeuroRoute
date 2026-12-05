"""Semantic cache (T-05.05, D9): API tests on the Docker DB (D31) with fake
models + the fake embedder (D25). The `config` fixture turns the cache off for
other tests; these turn it on with `_cached`."""

import asyncio

import asyncpg
import pytest
from fastapi.testclient import TestClient

from neuroroute.db.pool import Database
from neuroroute.pipeline.semantic_cache import skip_reason, store_reason
from neuroroute.pipeline.types import NormalizedRequest, TaskProfile
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.providers.registry import fake_registry
from tests.conftest import DOWN_DB_URL, open_app

APP = "support_bot"
Q = "How do I reset my training account password?"


def _run(url, sql, *args):
    async def go():
        conn = await asyncpg.connect(url)
        try:
            return await conn.fetch(sql, *args)
        finally:
            await conn.close()

    return asyncio.run(go())


@pytest.fixture
def clean(db_url):
    _run(db_url, "DELETE FROM semantic_cache")


def _cached(config, **cache):
    return config.model_copy(
        update={"cache": config.cache.model_copy(update={"enabled": True, **cache})}
    )


def _post(cfg, db_url, text, app_id=APP, reg=None, path="/v1/infer", **body):
    reg = reg or fake_registry(cfg)
    with TestClient(open_app(cfg, reg, Database(db_url))) as client:
        r = client.post(path, json={"app_id": app_id, "text": text, **body})
    return r, reg


def _model_calls(cfg, reg):
    return sum(len(reg.model(m.id).calls) for m in cfg.models)


def _rows(db_url, app_id=APP):
    return _run(db_url, "SELECT * FROM semantic_cache WHERE app_id = $1", app_id)


# --- hit / miss --------------------------------------------------------------------


def test_repeat_question_is_a_cache_hit_at_about_zero_cost(config, db_url, clean):
    cfg = _cached(config)
    first, _ = _post(cfg, db_url, Q)
    assert first.status_code == 200, first.text
    assert first.json()["trace"]["cache"]["hit"] is False
    assert first.json()["trace"]["cache"]["stored"] is True
    second, reg = _post(cfg, db_url, Q)
    body = second.json()
    assert second.status_code == 200
    assert _model_calls(cfg, reg) == 0
    assert body["answer"] == first.json()["answer"]
    cache = body["trace"]["cache"]
    assert cache["hit"] is True and cache["similarity"] >= 0.999
    assert cache["original_request_id"] == first.json()["request_id"]
    assert body["trace"]["totals"]["cost_usd_est"] < 1e-4
    assert body["trace"]["stop"]["reason"] == "cache hit"
    assert body["request_id"] != first.json()["request_id"]


def test_same_meaning_other_casing_and_spacing_hits(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q)
    r, reg = _post(cfg, db_url, "  how do I RESET my training account password ")
    assert r.json()["trace"]["cache"]["hit"] is True
    assert _model_calls(cfg, reg) == 0


def test_different_question_below_threshold_misses(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q)
    r, reg = _post(cfg, db_url, "Which courses does the training program offer this term?")
    assert r.json()["trace"]["cache"]["hit"] is False
    assert _model_calls(cfg, reg) > 0


def test_other_app_never_hits_this_apps_cache(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q, app_id="support_bot")
    r, reg = _post(cfg, db_url, Q, app_id="ar_assistant")
    assert r.json()["trace"]["cache"]["hit"] is False
    assert _model_calls(cfg, reg) > 0


def test_expired_entry_is_not_used_and_is_cleaned_up(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q)
    _run(db_url, "UPDATE semantic_cache SET created_at = now() - interval '2 days'")
    r, reg = _post(_cached(config, ttl_hours=24), db_url, Q)
    assert r.json()["trace"]["cache"]["hit"] is False
    assert _model_calls(cfg, reg) > 0
    rows = _rows(db_url)
    assert len(rows) == 1 and rows[0]["request_id"] is not None  # only the fresh one


def test_stream_endpoint_hits_too(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q)
    r, reg = _post(cfg, db_url, Q, path="/v1/infer/stream")
    assert r.status_code == 200
    assert "event: cache" in r.text and '"hit": true' in r.text.replace('"hit":true', '"hit": true')
    assert "event: final" in r.text
    assert _model_calls(cfg, reg) == 0


def test_hit_keeps_the_saved_sources(config, db_url, clean):
    cfg = _cached(config)
    _post(cfg, db_url, Q)
    sources = [{"n": 1, "kind": "doc", "title": "FAQ", "cited": True}]
    _run(
        db_url,
        "UPDATE semantic_cache SET sources = $1::jsonb",
        '[{"n": 1, "kind": "doc", "title": "FAQ", "cited": true}]',
    )
    r, _ = _post(cfg, db_url, Q)
    assert r.json()["sources"] == sources


# --- what is never stored ------------------------------------------------------------


def test_high_risk_question_is_never_cached(config, db_url, clean):
    cfg = _cached(config)
    q = "What dose of paracetamol is safe for my child?"
    _post(cfg, db_url, q)
    r, reg = _post(cfg, db_url, q)
    assert _rows(db_url) == []
    assert r.json()["trace"]["cache"] == {"hit": False, "skipped": "high risk"}
    assert _model_calls(cfg, reg) > 0


def _resp(low=False):
    from neuroroute.pipeline.types import InferResponse, Totals, Trace

    trace = Trace(
        normalized=_norm(Q),
        profile=TaskProfile(),
        plans=[],
        steps=[],
        totals=Totals(cost_usd_est=0, ms=0, tokens={"in": 0, "out": 0}),
    )
    return InferResponse(
        request_id="00000000-0000-0000-0000-000000000001",
        answer="a",
        confidence=0.9,
        low_confidence=low,
        trace=trace,
    )


def _plan(tool):
    from neuroroute.pipeline.types import Plan, PlanBudget, PlanNode

    return Plan(
        nodes=[PlanNode(id="t", type="tool", tool=tool)],
        budget=PlanBudget(max_cost_usd=1, max_ms=1000, max_steps=3),
    )


@pytest.mark.parametrize(
    ("low", "profile", "plans", "reason"),
    [
        (False, {}, [], None),
        (True, {}, [], "low confidence"),
        (False, {"risk": "high"}, [], "high risk"),  # e.g. the LLM judge found risk
        (False, {"needs_tool": "web_search"}, [], "time-sensitive"),
        (False, {}, ["clock"], "time-sensitive"),  # a re-plan added the clock
        (False, {}, ["calculator"], None),
    ],
)
def test_store_rules(low, profile, plans, reason):
    got = store_reason(_resp(low), TaskProfile(**profile), [_plan(t) for t in plans])
    assert got == reason


def test_low_confidence_answer_is_not_stored_end_to_end(config, db_url, clean, monkeypatch):
    from neuroroute.pipeline import semantic_cache

    monkeypatch.setattr(semantic_cache, "store_reason", lambda *a: "low confidence")
    cfg = _cached(config)
    r, _ = _post(cfg, db_url, Q)
    assert r.json()["trace"]["cache"]["stored"] is False
    assert r.json()["trace"]["cache"]["not_stored"] == "low confidence"
    assert _rows(db_url) == []


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("What time is it now?", "time-sensitive"),
        ("What is the latest news about the cricket match today?", "time-sensitive"),
    ],
)
def test_time_sensitive_question_bypasses_cache(config, db_url, clean, text, reason):
    cfg = _cached(config)
    r, _ = _post(cfg, db_url, text)
    assert r.json()["trace"]["cache"]["skipped"] == reason
    assert _rows(db_url) == []


def test_request_with_file_bypasses_cache(config, db_url, clean):
    from tests.test_input_limits import _b64, _png

    cfg = _cached(config)
    r, _ = _post(cfg, db_url, "What is in this picture?", image=_b64(_png(32, 32)))
    assert r.json()["trace"]["cache"] == {"hit": False, "skipped": "has a file"}
    assert _rows(db_url) == []


def test_cache_off_in_config_does_nothing(config, db_url, clean):
    _post(config, db_url, Q)
    r, reg = _post(config, db_url, Q)
    assert r.json()["trace"]["cache"] is None
    assert _rows(db_url) == [] and _model_calls(config, reg) > 0


# --- failures never break the answer ------------------------------------------------


def test_embedder_failure_is_a_miss_not_an_error(config, db_url, clean):
    cfg = _cached(config)
    emb = FakeEmbedder(cfg.embedding.model, cfg.embedding.dim, fail_on_call=1)
    r, reg = _post(cfg, db_url, Q, reg=fake_registry(cfg, embedder=emb))
    assert r.status_code == 200
    assert r.json()["trace"]["cache"]["skipped"] == "lookup failed"
    assert _model_calls(cfg, reg) > 0


def test_database_down_still_answers(config):
    cfg = _cached(config)
    reg = fake_registry(cfg)
    with TestClient(open_app(cfg, reg, Database(DOWN_DB_URL))) as client:
        r = client.post("/v1/infer", json={"app_id": APP, "text": Q})
    assert r.status_code == 200
    assert r.json()["trace"]["cache"]["skipped"] == "lookup failed"


# --- skip rules (unit) ---------------------------------------------------------------


def _norm(text, **flags):
    return NormalizedRequest(app_id=APP, text=text, length=len(text), **flags)


@pytest.mark.parametrize(
    ("req", "reason"),
    [
        (_norm(Q), None),
        (_norm("Is it safe to take ibuprofen with alcohol?"), "high risk"),
        (_norm("What's today's date?"), "time-sensitive"),
        (_norm("describe", has_image=True, input_types=["text", "image"]), "has a file"),
        (_norm("summary", has_doc=True, input_types=["text", "document"]), "has a file"),
        (_norm("hi", has_audio=True, input_types=["audio"]), "has a file"),
        (_norm("my email is [EMAIL]", has_pii=True), "has personal data"),
        (_norm(""), "empty"),
    ],
)
def test_skip_rules(config, req, reason):
    assert skip_reason(req, config) == reason


@pytest.mark.parametrize("field", ["threshold", "ttl_hours"])
def test_cache_config_must_be_positive(tmp_path, field):
    import yaml

    from neuroroute.config import DEFAULT_CONFIG_PATH, ConfigError, load_config

    data = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    data["cache"][field] = 0
    p = tmp_path / "cfg.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ConfigError, match=f"cache.{field}"):
        load_config(p)


def test_reingesting_the_apps_docs_clears_its_cache(config, db_url, clean, tmp_path):
    from neuroroute.rag.ingest import ingest_folder

    cfg = _cached(config)
    _post(cfg, db_url, Q, app_id="support_bot")
    _post(cfg, db_url, Q, app_id="ar_assistant")
    (tmp_path / "faq.md").write_text("# FAQ\n\nReset your password in Settings.", "utf-8")

    async def ingest():
        conn = await asyncpg.connect(db_url)
        try:
            emb = FakeEmbedder(cfg.embedding.model, cfg.embedding.dim)
            await ingest_folder(conn, emb, "support_bot", tmp_path)
        finally:
            await conn.close()

    asyncio.run(ingest())
    assert _rows(db_url, "support_bot") == []
    assert len(_rows(db_url, "ar_assistant")) == 1  # other apps keep theirs
