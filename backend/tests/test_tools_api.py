"""API-level tool tests (T-02.01): maths routes to the calculator; tool disagreement
reruns the tool. Fake models only (D25, D30); one test saves to the Docker DB (D31)."""

import asyncio
import json

import asyncpg
from fastapi.testclient import TestClient

from neuroroute.db.pool import Database
from neuroroute.main import create_app
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app

QUESTION = {"app_id": "ar_assistant", "text": "What is 17% of 2,340?"}


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


async def _saved_steps(url, request_id):
    conn = await asyncpg.connect(url)
    try:
        row = await conn.fetchrow(
            "SELECT steps FROM traces WHERE request_id = $1::uuid", request_id
        )
        return json.loads(row["steps"])
    finally:
        await conn.close()


def test_maths_routes_to_calculator_and_agreement_raises_confidence(config, db_url):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["17% of 2,340 is 397.8."]}, default=None)

    r = _post(create_app(config, reg, Database(db_url)), QUESTION)

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "17% of 2,340 is 397.8."
    assert body["low_confidence"] is False
    trace = body["trace"]
    assert trace["profile"]["needs_tool"] == "calculator"
    (plan,) = trace["plans"]
    assert [(n["type"], n["tool"] or n["tier"]) for n in plan["nodes"]] == [
        ("tool", "calculator"),
        ("generate", "small"),
        ("check", None),
    ]
    tool, gen, check = trace["steps"]
    assert tool["type"] == "tool" and tool["error"] is None
    assert tool["output"]["input"] == "(17/100)*2340"
    assert tool["output"]["result"]["text"] == "397.8"
    assert tool["ms"] >= 0
    assert check["output"]["signals"]["tool_agreement"] == 1.0
    assert body["confidence"] > check["output"]["signals"]["prior"]  # agreement raised it
    assert trace["escalations"] == []

    saved = asyncio.run(_saved_steps(db_url, body["request_id"]))
    assert saved[0]["type"] == "tool"
    assert saved[0]["output"]["result"]["value"] == 397.8


def test_tool_disagreement_reruns_tool_and_recomputes(config):
    small = config.tiers["small"]
    reg = fake_registry(
        config,
        {
            small: [
                "It's about 398.",  # plan 0: answer doesn't match the calculator
                '{"expression": "0.17 * 2340"}',  # plan 1: rerun → model re-extracts
                "It is 397.8.",  # plan 1: recomputed answer
            ]
        },
        default=None,
    )

    body = _post(no_db_app(config, reg), QUESTION).json()

    assert body["answer"] == "It is 397.8."
    assert body["low_confidence"] is False
    trace = body["trace"]
    (esc,) = trace["escalations"]
    assert esc["failed_signal"] == "tool_disagreement"
    assert "rerun the tool" in esc["reason"]
    assert len(trace["plans"]) == 2
    tools = [s for s in trace["steps"] if s["type"] == "tool"]
    assert [t["output"]["extracted_by"] for t in tools] == ["rules", "model"]
    assert [t["plan_index"] for t in tools] == [0, 1]
    checks = [s for s in trace["steps"] if s["type"] == "check"]
    assert [c["output"]["signals"]["tool_agreement"] for c in checks] == [0.0, 1.0]


def test_calculator_failure_falls_back_to_model_answer(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["About 7."]}, default=None)

    r = _post(no_db_app(config, reg), {"app_id": "ar_assistant", "text": "What is 9^9^9^9?"})

    assert r.status_code == 200
    tool = r.json()["trace"]["steps"][0]
    assert "too large" in tool["error"]
    assert "tool_agreement" not in r.json()["trace"]["steps"][2]["output"]["signals"]


def test_date_question_does_not_use_calculator(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["It was a Thursday."]})

    body = _post(
        no_db_app(config, reg), {"app_id": "ar_assistant", "text": "What day was 2024-12-05?"}
    ).json()

    assert body["trace"]["profile"]["needs_tool"] == "none"
    assert "tool" not in [s["type"] for s in body["trace"]["steps"]]


# --- web search + clock routes (T-02.02) ------------------------------------------------

from datetime import UTC, datetime  # noqa: E402

from neuroroute.providers.base import SearchHit, Timeout  # noqa: E402
from neuroroute.providers.fakes import FakeWebSearch  # noqa: E402

MARS = [
    SearchHit("Rover lands on Mars", "https://example.org/rover", "The rover landed on Friday."),
    SearchHit("Mission timeline", "https://example.com/timeline", "Launch was in 2025."),
]


def test_latest_news_uses_web_search_and_cites_sources(config):
    small = config.tiers["small"]
    search = FakeWebSearch([MARS])
    reg = fake_registry(config, {small: ["The rover landed on Friday [1]."]}, web_search=search)

    body = _post(
        no_db_app(config, reg),
        {"app_id": "ar_assistant", "text": "What's the latest news on the Mars mission?"},
    ).json()

    assert body["answer"] == "The rover landed on Friday [1]."
    assert [(s["n"], s["url"]) for s in body["sources"]] == [
        (1, "https://example.org/rover"),
        (2, "https://example.com/timeline"),
    ]
    trace = body["trace"]
    assert trace["profile"]["needs_tool"] == "web_search"
    tool = trace["steps"][0]
    assert (tool["type"], tool["output"]["tool"], tool["error"]) == ("tool", "web_search", None)
    assert len(search.calls) == 1
    system = reg.model(small).calls[0][0].content
    assert "[1] Rover lands on Mars" in system and "[2] Mission timeline" in system


def test_search_failure_still_answers_with_reason(config):
    small = config.tiers["small"]
    search = FakeWebSearch([Timeout("tavily timed out")])
    reg = fake_registry(config, {small: ["I can't check live news right now."]}, web_search=search)

    r = _post(no_db_app(config, reg), {"app_id": "ar_assistant", "text": "Any news on Mars today?"})

    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "I can't check live news right now."
    assert body["sources"] == []
    tool = body["trace"]["steps"][0]
    assert "tavily timed out" in tool["error"]


def test_date_question_uses_clock_in_app_timezone(config):
    small = config.tiers["small"]
    frozen = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)  # already Sunday in India
    reg = fake_registry(config, {small: ["Today is Sunday, 6 December 2026."]}, now=lambda: frozen)

    body = _post(
        no_db_app(config, reg), {"app_id": "ar_assistant", "text": "What's the date today?"}
    ).json()

    trace = body["trace"]
    assert trace["profile"]["needs_tool"] == "clock"
    tool = trace["steps"][0]
    assert tool["output"]["input"] == "Asia/Kolkata"
    assert tool["output"]["result"]["date"] == "Sunday, 6 December 2026"
    assert "Sunday, 6 December 2026" in reg.model(small).calls[0][0].content
    assert body["sources"] == []
    check = next(s for s in trace["steps"] if s["type"] == "check")
    assert "tool_agreement" not in check["output"]["signals"]  # calculator only


def test_verifier_missing_evidence_adds_web_search(config):
    small, medium, large = (config.tiers[t] for t in ("small", "medium", "large"))
    reg = fake_registry(
        config,
        {
            small: ["Take 500 mg.", "Take 500 mg to 1000 mg every 4 to 6 hours [1]."],
            medium: ["Take 500 mg.", "Take 500 mg to 1000 mg every 4 to 6 hours."],
            large: ["SCORE: 2\nREASON: no evidence given", "SCORE: 9\nREASON: matches source"],
        },
        default=None,
        web_search=FakeWebSearch(
            [[SearchHit("Paracetamol dosing", "https://who.example/p", "500 mg to 1000 mg.")]]
        ),
    )

    body = _post(
        no_db_app(config, reg),
        {"app_id": "ar_assistant", "text": "What dose of paracetamol is safe for adults?"},
    ).json()

    trace = body["trace"]
    (esc,) = trace["escalations"]
    assert esc["failed_signal"] == "verifier_low"
    assert "add web search" in esc["reason"]
    second = trace["plans"][1]
    assert ("web_search", "web_search") in [(n["id"], n["tool"]) for n in second["nodes"]]
    assert body["answer"].endswith("[1].")
    assert body["sources"][0]["url"] == "https://who.example/p"
    assert body["low_confidence"] is False


def test_sources_say_which_were_cited_and_made_up_citation_escalates(config):
    small, medium = config.tiers["small"], config.tiers["medium"]
    reg = fake_registry(
        config,
        {small: ["It landed on Friday [3]."], medium: ["It landed on Friday [2]."]},
        web_search=FakeWebSearch([MARS, MARS]),
    )
    body = _post(
        no_db_app(config, reg),
        {"app_id": "ar_assistant", "text": "What's the latest news on the Mars mission?"},
    ).json()

    (esc,) = body["trace"]["escalations"]
    assert esc["failed_signal"] == "bad_citation"  # only 2 sources; [3] was invented
    assert body["answer"] == "It landed on Friday [2]."
    assert [(s["n"], s["cited"]) for s in body["sources"]] == [(1, False), (2, True)]
