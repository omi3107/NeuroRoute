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
