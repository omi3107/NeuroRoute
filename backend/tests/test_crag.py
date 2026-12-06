"""Corrective check (CRAG, T-03.05, D42): weak retrieval -> one rewritten retry ->
web search if available -> else "not in my knowledge". Fake models, re-rankers and
web search (D25, D30); Docker DB (D31)."""

import asyncio

import pytest

from neuroroute.config import RagConfig
from neuroroute.db.pool import Database
from neuroroute.pipeline.executor import NOT_IN_KNOWLEDGE
from neuroroute.providers.base import SearchHit
from neuroroute.providers.fakes import FakeReranker, FakeWebSearch
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.rerank import relevance
from tests.conftest import open_app
from tests.test_rag_api import (
    APP,
    QUESTION,
    _load,
    _post,
    standard_tutor,
)


@pytest.fixture
def config(config):
    return standard_tutor(config)


UNRELATED = {"app_id": APP, "text": "Which lesson covers volcano eruptions on Mars?"}
RETRY = '{"queries": ["volcano eruptions on Mars"]}'


class _Steps(FakeReranker):
    """Every doc gets the same score; the score changes per call."""

    def __init__(self, per_call: list[float]):
        super().__init__()
        self._per_call = list(per_call)

    async def rerank(self, query, docs):
        self.calls.append((query, list(docs)))
        return [self._per_call.pop(0)] * len(docs)


def _retrieve(body) -> dict:
    return next(s for s in body["trace"]["steps"] if s["type"] == "retrieve")


@pytest.mark.parametrize(
    ("score", "used", "want"),
    [(0.76, "cohere", 0.76), (3.0, "fake", 1.0), (-1.0, "fake", 0.0), (0.0, "local", 0.5)],
)
def test_relevance_maps_scores_to_0_1(score, used, want):
    assert relevance(score, used) == pytest.approx(want)


def test_unrelated_question_without_web_search_says_not_in_my_knowledge(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [RETRY]}, default="Olympus Mons erupts [1].")
    reg.web_search = None  # no web search available
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), UNRELATED).json()

    assert body["answer"] == NOT_IN_KNOWLEDGE
    assert body["low_confidence"] is False
    assert body["sources"] == []
    crag = _retrieve(body)["output"]["crag"]
    assert crag["grade"]["weak"] is True and crag["top_relevance"] == 0.0
    assert crag["retry"]["queries"] == ["volcano eruptions on Mars"]
    assert crag["retry"]["weak"] is True
    assert crag["action"] == "not_in_knowledge"
    assert body["trace"]["escalations"] == []  # no pointless re-plans
    # the answering model was never asked to answer (only the rewrite call)
    assert len(reg.model(small).calls) == 1


def test_weak_docs_switch_to_web_search_and_cite_it(config, db_url, tmp_path):
    small = config.tiers["small"]
    web = FakeWebSearch(
        [[SearchHit("Mars volcanoes", "https://news.example/mars", "Olympus Mons")]]
    )
    reg = fake_registry(config, {small: [RETRY, "Olympus Mons is a volcano [1]."]}, web_search=web)
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), UNRELATED).json()

    out = _retrieve(body)["output"]
    assert out["crag"]["action"] == "web_search"
    assert out["sources"] == []  # weak doc sections are dropped
    assert [(s["n"], s["kind"]) for s in body["sources"]] == [(1, "web")]
    assert body["sources"][0]["cited"] is True
    prompt = reg.model(small).calls[1][0].content
    assert "did not cover the question" in prompt and "[1] Mars volcanoes" in prompt


def test_weak_first_search_fixed_by_the_retry(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(
        config,
        {small: ['{"queries": ["blend sounds into a word"]}', "Blend each sound [1]."]},
        reranker=_Steps([0.01, 0.9]),  # weak, then strong
    )
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), QUESTION).json()

    crag = _retrieve(body)["output"]["crag"]
    assert crag["grade"]["weak"] is True
    assert crag["retry"]["weak"] is False and crag["action"] == "use_docs"
    assert body["sources"][0]["kind"] == "doc"


def test_strong_retrieval_is_used_without_retry(config, db_url, tmp_path):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: ["Blend each sound [1]."]})
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(config, reg, Database(db_url)), QUESTION).json()
    crag = _retrieve(body)["output"]["crag"]
    assert crag["action"] == "use_docs" and "retry" not in crag
    assert crag["top_relevance"] == 1.0


def test_crag_off_in_config_keeps_weak_docs(config, db_url, tmp_path):
    cfg = config.model_copy(update={"rag": RagConfig(crag=False)})
    small = cfg.tiers["small"]
    reg = fake_registry(cfg, {small: ["Not sure."]})
    asyncio.run(_load(db_url, tmp_path, reg))
    body = _post(open_app(cfg, reg, Database(db_url)), UNRELATED).json()
    assert _retrieve(body)["output"]["crag"] is None
    assert body["answer"] != NOT_IN_KNOWLEDGE


def test_plan_with_its_own_web_search_is_not_searched_twice(config, db_url, tmp_path):
    small = config.tiers["small"]
    web = FakeWebSearch([[SearchHit("Mars volcanoes", "https://news.example/mars", "Olympus")]])
    reg = fake_registry(config, {small: [RETRY, "Olympus Mons [1]."]}, web_search=web)
    asyncio.run(_load(db_url, tmp_path, reg))
    question = {
        "app_id": APP,
        "text": "Which lesson covers volcano eruptions on Mars? Latest news today?",
    }
    body = _post(open_app(config, reg, Database(db_url)), question).json()

    plan_nodes = [n["type"] for n in body["trace"]["plans"][0]["nodes"]]
    assert "tool" in plan_nodes  # the plan's own web_search node
    assert _retrieve(body)["output"]["crag"]["action"] == "plan_web_search"
    assert len(web.calls) == 1  # one web search, not two
    assert [(s["n"], s["kind"]) for s in body["sources"]] == [(1, "web")]


def test_weak_docs_with_an_upload_skip_web_search_and_use_the_upload(config, db_url, tmp_path):
    """Real smoke bug (D67): a weak KB + uploaded file ran a web search, and the
    answer cited unrelated web pages instead of the upload. The upload is the
    evidence: CRAG must not search the web when the user sent a document."""
    import base64

    web = FakeWebSearch(
        [[SearchHit("Washing machine motors", "https://web.example/w", "12 year motor warranty")]]
    )
    reg = fake_registry(config, default="The motor warranty is 2 years [1].", web_search=web)
    asyncio.run(_load(db_url, tmp_path, reg))
    doc = base64.b64encode(b"# Zentro\n\nVolcano warranty is exactly 2 years.").decode()
    body = _post(
        open_app(config, reg, Database(db_url)),
        {**UNRELATED, "document": {"data": doc, "filename": "manual.md"}},
    ).json()

    assert web.calls == []
    assert _retrieve(body)["output"]["crag"]["action"] == "use_upload"
    assert [s["kind"] for s in body["sources"]] == ["doc"]
    assert body["sources"][0]["upload"] is True
    assert _retrieve(body)["error"] is None and body["trace"]["escalations"] == []
