"""API tests for document requests (T-04.02): doc_read cites the uploaded doc;
short docs go in whole (no DB needed), long docs use a temporary per-request
index in the Docker DB that is removed after the request. Fake clients only
(D25, D30, D31). One constant app_id; the inputs vary."""

import asyncio
import base64

import asyncpg
import pytest
from fastapi.testclient import TestClient

from neuroroute.db.pool import Database
from neuroroute.main import create_app
from neuroroute.pipeline.estimator import rules_profile
from neuroroute.pipeline.normalizer import Normalizer
from neuroroute.pipeline.types import DocumentIn, InferRequest
from neuroroute.providers.fakes import FakeReply
from neuroroute.providers.registry import fake_registry
from tests.conftest import no_db_app
from tests.test_document_input import make_pdf

APP = "support_bot"

SHORT = "# Warranty\n\nThe Zentro blender has a 2 year warranty on the motor."
FILLER = " ".join(
    f"Paragraph {i} talks about general topics like weather and food." for i in range(400)
)
LONG = (
    f"# Intro\n\n{FILLER}\n\n# Warranty\n\n"
    f"The Zentro blender motor warranty lasts exactly two years.\n\n# More\n\n{FILLER}"
)


def _doc(text: str, name="manual.md") -> dict:
    return {"data": base64.b64encode(text.encode()).decode(), "filename": name}


def _post(app, body):
    with TestClient(app) as client:
        return client.post("/v1/infer", json=body)


async def _count(url, sql, *args):
    conn = await asyncpg.connect(url)
    try:
        return await conn.fetchval(sql, *args)
    finally:
        await conn.close()


def _gen_system(reg, body):
    gen = next(s for s in body["trace"]["steps"] if s["type"] == "generate")
    return reg.model(gen["model_id"]).calls[0][0].content


# --- normalizer + estimator --------------------------------------------------


def test_document_flags_and_doc_qa(config):
    n = Normalizer(config).normalize(
        InferRequest(
            app_id=APP, text="How long is the warranty?", document=DocumentIn(**_doc(SHORT))
        )
    )
    assert n.input_types == ["text", "document"]
    assert n.has_doc and n.document.type == "md" and n.document.doc_tokens > 0
    assert "doc_content" not in n.model_dump()
    p = rules_profile(n, config)
    assert p.needs_doc and p.task == "doc_qa"


def test_document_only_gets_a_default_question(config):
    n = Normalizer(config).normalize(InferRequest(app_id=APP, document=DocumentIn(**_doc(SHORT))))
    assert n.input_types == ["document"] and n.text


# --- API: short doc, no database ----------------------------------------------


def test_short_doc_is_read_whole_and_cited_without_db(config):
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [FakeReply("The motor has a 2 year warranty [1].")]})
    r = _post(
        no_db_app(config, reg),
        {"app_id": APP, "text": "How long is the warranty?", "document": _doc(SHORT)},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    nodes = [n["type"] for n in body["trace"]["plans"][0]["nodes"]]
    assert nodes[0] == "doc_read"
    step = next(s for s in body["trace"]["steps"] if s["type"] == "doc_read")
    assert step["error"] is None and step["output"]["mode"] == "whole"

    (src,) = body["sources"]
    assert src["source"] == "manual.md" and src["upload"] is True and src["cited"] is True
    system = _gen_system(reg, body)
    assert "2 year warranty" in system and "uploaded" in system.lower()


def test_long_doc_without_db_says_so(config, registry):
    r = _post(
        no_db_app(config, registry), {"app_id": APP, "text": "warranty?", "document": _doc(LONG)}
    )
    assert r.status_code == 200
    step = next(s for s in r.json()["trace"]["steps"] if s["type"] == "doc_read")
    assert step["error"] and "database" in step["error"]


# --- API: long doc, temporary index in the Docker DB ---------------------------


def test_long_doc_uses_temp_index_cites_it_and_cleans_up(config, db_url):
    reg = fake_registry(config, default="Two years [1].")
    r = _post(
        create_app(config, reg, Database(db_url)),
        {
            "app_id": APP,
            "text": "How long is the Zentro blender motor warranty?",
            "document": _doc(LONG),
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    step = next(s for s in body["trace"]["steps"] if s["type"] == "doc_read")
    out = step["output"]
    assert step["error"] is None and out["mode"] == "index" and out["indexed_chunks"] > 1
    assert out["sources"][0]["source"] == "manual.md"
    assert "two years" in out["sources"][0]["text"]
    assert body["sources"][0]["upload"] is True and body["sources"][0]["cited"] is True

    # temp chunks are gone after the request
    left = asyncio.run(_count(db_url, "SELECT count(*) FROM documents WHERE ephemeral"))
    assert left == 0
    left = asyncio.run(_count(db_url, "SELECT count(*) FROM chunks WHERE ephemeral"))
    assert left == 0


def test_temp_chunks_are_removed_even_when_the_request_fails(config, db_url):
    from neuroroute.providers.base import Timeout

    reg = fake_registry(config, default=Timeout("slow"))
    r = _post(
        create_app(config, reg, Database(db_url)),
        {"app_id": APP, "text": "warranty?", "document": _doc(LONG)},
    )
    assert r.status_code == 502
    assert asyncio.run(_count(db_url, "SELECT count(*) FROM chunks WHERE ephemeral")) == 0


def test_uploads_never_show_up_in_app_retrieval(config, db_url):
    """Normal app search excludes temporary chunks (they are another user's file)."""
    from neuroroute.rag.retriever import Retriever
    from neuroroute.rag.upload import index_upload, remove_upload

    reg = fake_registry(config)
    norm = Normalizer(config).normalize(
        InferRequest(app_id=APP, text="q", document=DocumentIn(**_doc(LONG)))
    )

    async def run():
        db = Database(db_url)
        await db.open()
        upload_id = "00000000-0000-0000-0000-0000000000aa"
        try:
            await index_upload(
                db, reg.embedder, APP, upload_id, norm.doc_content.parsed, "manual.md"
            )
            ret = Retriever(db, reg.embedder, config.rag)
            app_hits = await ret.search(APP, "Zentro blender motor warranty")
            own = await ret.search(APP, "Zentro blender motor warranty", upload_id=upload_id)
            return app_hits, own
        finally:
            await remove_upload(db, upload_id)
            await db.close()

    app_hits, own = asyncio.run(run())
    assert all(h.metadata.get("source") != "manual.md" for h in app_hits.hits)
    assert own.hits and all(h.metadata.get("source") == "manual.md" for h in own.hits)


# --- limits through the API ----------------------------------------------------


@pytest.mark.parametrize(
    ("doc", "status"),
    [
        ({"data": "eA==", "filename": "a.exe"}, 422),
        ({"data": "x"}, 422),  # no filename
        ("just a string", 422),
    ],
)
def test_bad_document_is_4xx(config, registry, doc, status):
    r = _post(no_db_app(config, registry), {"app_id": APP, "text": "hi", "document": doc})
    assert r.status_code == status


def test_page_limit_through_api(config, registry):
    cfg = config.model_copy(
        update={"limits": config.limits.model_copy(update={"document_pages": 2})}
    )
    pdf = base64.b64encode(make_pdf(["a page of text here", "b", "c"])).decode()
    r = _post(
        no_db_app(cfg, registry),
        {"app_id": APP, "text": "hi", "document": {"data": pdf, "filename": "x.pdf"}},
    )
    assert r.status_code == 413


def test_app_docs_empty_does_not_block_an_answer_from_the_upload():
    """CRAG's "not in my knowledge" (app KB) must not silence the uploaded doc."""
    from neuroroute.pipeline.sources import should_abstain

    kb_empty = {"node": "retrieve", "sources": [], "crag": {"action": "not_in_knowledge"}}
    upload = {"node": "doc_read", "sources": [{"n": 1, "section": "s", "text": "t"}]}
    assert should_abstain([kb_empty]) is True
    assert should_abstain([kb_empty, upload]) is False


# --- scanned PDF via vision OCR (T-04.03) ---------------------------------------


def _scan_body():
    pdf = base64.b64encode(make_pdf(["", ""])).decode()
    return {
        "app_id": APP,
        "text": "How long is the warranty?",
        "document": {"data": pdf, "filename": "scan.pdf"},
    }


def test_scanned_pdf_is_read_by_vision_and_answered(config):
    from neuroroute.pipeline.executor import vision_chain

    vis = vision_chain(config, fake_registry(config))[0]
    pages = ["# Warranty\nThe motor warranty is 2 years.", "Page two text."]
    reg = fake_registry(config, {vis: pages}, default="The motor has a 2 year warranty [1].")
    r = _post(no_db_app(config, reg), _scan_body())
    assert r.status_code == 200, r.text
    body = r.json()
    step = next(s for s in body["trace"]["steps"] if s["type"] == "doc_read")
    assert step["error"] is None and step["output"]["mode"] == "whole"
    ocr = step["output"]["ocr"]
    assert ocr["pages"] == [1, 2] and ocr["model_id"] == vis and ocr["error"] is None
    assert step["cost_usd_est"] > 0
    assert len(reg.model(vis).images) == 2  # one page image per call
    assert "2 years" in step["output"]["sources"][0]["text"]
    assert body["trace"]["normalized"]["document"]["is_scanned"] is True


def test_scanned_pdf_ocr_failure_is_recorded(config):
    from neuroroute.pipeline.executor import vision_chain
    from neuroroute.providers.base import Timeout

    chain = vision_chain(config, fake_registry(config))
    scripts = {mid: [Timeout("slow")] * 4 for mid in chain}
    reg = fake_registry(config, scripts, default="Sorry, I could not read it.")
    r = _post(no_db_app(config, reg), _scan_body())
    assert r.status_code == 200
    step = next(s for s in r.json()["trace"]["steps"] if s["type"] == "doc_read")
    assert step["error"] and "ocr" in step["error"]
