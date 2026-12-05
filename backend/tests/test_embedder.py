"""Embedder role (D28): Gemini client over MockTransport, the fake, and the disk cache."""

import json
import math

import httpx
import pytest

from neuroroute.providers.base import EmbedDoc, ProviderError, RateLimited
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.providers.http_clients import GeminiEmbedder
from neuroroute.rag.embed_cache import CachedEmbedder

DIM = 4


def _gemini(handler, **kw) -> GeminiEmbedder:
    return GeminiEmbedder(
        "gemini-embedding-2", "test-key", dim=DIM, transport=httpx.MockTransport(handler), **kw
    )


def _reply(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    return httpx.Response(
        200, json={"embeddings": [{"values": [3.0, 4.0, 0.0, 0.0]} for _ in body["requests"]]}
    )


async def test_gemini_formats_documents_and_queries_as_its_docs_say():
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content)))
        return _reply(request)

    emb = _gemini(handler)
    vecs = await emb.embed_documents([EmbedDoc("Guide > Battery", "Charge it.")])
    q = await emb.embed_query("how to charge?")

    path, body = seen[0]
    assert path == "/v1beta/models/gemini-embedding-2:batchEmbedContents"
    req = body["requests"][0]
    assert req["model"] == "models/gemini-embedding-2"
    assert req["outputDimensionality"] == DIM
    assert req["content"]["parts"][0]["text"] == "title: Guide > Battery | text: Charge it."
    assert "taskType" not in req  # gemini-embedding-2 rejects task_type
    assert seen[1][1]["requests"][0]["content"]["parts"][0]["text"] == (
        "task: search result | query: how to charge?"
    )
    assert vecs == [[0.6, 0.8, 0.0, 0.0]]  # L2-normalised
    assert q == [0.6, 0.8, 0.0, 0.0]


async def test_gemini_batches_at_most_100_texts_per_call():
    sizes = []

    def handler(request):
        sizes.append(len(json.loads(request.content)["requests"]))
        return _reply(request)

    vecs = await _gemini(handler).embed_documents([EmbedDoc("t", f"x{i}") for i in range(250)])
    assert sizes == [100, 100, 50]
    assert len(vecs) == 250


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"embeddings": []}),  # wrong count
        httpx.Response(200, json={"embeddings": [{"values": [1.0, 2.0]}]}),  # wrong dim
        httpx.Response(200, json={"oops": 1}),
    ],
)
async def test_gemini_bad_response_is_provider_error(response):
    with pytest.raises(ProviderError):
        await _gemini(lambda r: response).embed_documents([EmbedDoc("t", "x")])


async def test_gemini_429_is_rate_limited():
    with pytest.raises(RateLimited):
        await _gemini(lambda r: httpx.Response(429)).embed_query("x")


async def test_gemini_without_key_fails_without_calling():
    emb = GeminiEmbedder("gemini-embedding-2", None, dim=DIM, transport=httpx.MockTransport(_reply))
    with pytest.raises(ProviderError, match="API key"):
        await emb.embed_query("x")


async def test_fake_embedder_is_deterministic_normalised_and_meaningful():
    fake = FakeEmbedder("fake-embed", dim=64)
    a, b, c = await fake.embed_documents(
        [
            EmbedDoc("t", "charge the headset"),
            EmbedDoc("t", "charge the headset"),
            EmbedDoc("t", "blending sounds in phonics"),
        ]
    )
    assert a == b
    assert math.isclose(sum(x * x for x in a), 1.0)
    q = await fake.embed_query("how do I charge the headset")
    cos = lambda u, v: sum(x * y for x, y in zip(u, v, strict=True))  # noqa: E731
    assert cos(q, a) > cos(q, c)
    assert fake.calls == [
        ["title: t | text: charge the headset"] * 2
        + ["title: t | text: blending sounds in phonics"],
        ["query: how do I charge the headset"],
    ]


async def test_cache_skips_texts_already_embedded_and_survives_restart(tmp_path):
    path = tmp_path / "emb.sqlite"
    fake = FakeEmbedder("fake-embed", dim=8)
    docs = [EmbedDoc("t", "one"), EmbedDoc("t", "two")]
    first = await CachedEmbedder(fake, path).embed_documents(docs)
    again = await CachedEmbedder(fake, path).embed_documents([*docs, EmbedDoc("t", "three")])
    assert again[:2] == first
    assert len(fake.calls) == 2
    assert fake.calls[1] == ["title: t | text: three"]  # only the new text was sent


async def test_cache_dedupes_and_batches_misses(tmp_path):
    fake = FakeEmbedder("fake-embed", dim=8)
    cached = CachedEmbedder(fake, tmp_path / "e.sqlite", batch_size=2)
    docs = [EmbedDoc("t", t) for t in ["a", "b", "a", "c", "d"]]
    vecs = await cached.embed_documents(docs)
    assert [len(c) for c in fake.calls] == [2, 2]  # a, b | c, d
    assert vecs[0] == vecs[2]


async def test_cache_key_includes_model_and_dim(tmp_path):
    path = tmp_path / "e.sqlite"
    small, big = FakeEmbedder("fake-embed", dim=8), FakeEmbedder("fake-embed", dim=16)
    await CachedEmbedder(small, path).embed_documents([EmbedDoc("t", "x")])
    [v] = await CachedEmbedder(big, path).embed_documents([EmbedDoc("t", "x")])
    assert len(v) == 16
    assert len(big.calls) == 1


async def test_failed_batch_keeps_earlier_batches_cached(tmp_path):
    path = tmp_path / "e.sqlite"
    fake = FakeEmbedder("fake-embed", dim=8, fail_on_call=2)
    with pytest.raises(RateLimited):
        await CachedEmbedder(fake, path, batch_size=1).embed_documents(
            [EmbedDoc("t", "a"), EmbedDoc("t", "b")]
        )
    retry = FakeEmbedder("fake-embed", dim=8)
    await CachedEmbedder(retry, path, batch_size=1).embed_documents(
        [EmbedDoc("t", "a"), EmbedDoc("t", "b")]
    )
    assert retry.calls == [["title: t | text: b"]]  # resume: only the failed text again


def test_registries_provide_an_embedder(config):
    from neuroroute.config import Secrets
    from neuroroute.providers.registry import build_registry, fake_registry

    fake = fake_registry(config).embedder
    assert isinstance(fake, FakeEmbedder)
    assert fake.dim == config.embedding.dim
    real = build_registry(config, Secrets(_env_file=None)).embedder
    assert isinstance(real.inner, GeminiEmbedder)  # paced (D65)
    assert real.model_id == config.embedding.model
