"""Re-ranker (T-03.03, D40): Cohere Rerank main, local ONNX MiniLM fallback.
Fakes only (D25); the local model smoke test runs only if the model was downloaded."""

import asyncio
import json

import httpx
import pytest

from neuroroute.providers.base import ProviderError, RateLimited, Timeout
from neuroroute.providers.fakes import FakeReranker
from neuroroute.providers.http_clients import CohereReranker
from neuroroute.rag.rerank import (
    DEFAULT_LOCAL_DIR,
    FallbackReranker,
    LocalOnnxReranker,
)

DOCS = ["the cat sat", "dogs bark loudly", "a cat and a dog"]


async def test_main_reranker_used_when_it_answers():
    main, local = FakeReranker([[0.1, 0.9, 0.5]]), FakeReranker()
    r = await FallbackReranker(main, local, timeout_s=1).rerank("q", DOCS)
    assert r.used == "fake"  # the main re-ranker's provider name
    assert r.scores == [0.1, 0.9, 0.5]
    assert r.fallback_reason is None
    assert local.calls == []
    assert r.ms >= 0


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (RateLimited("cohere: rate limited (429)"), "429"),
        (Timeout("cohere: timed out"), "timed out"),
        (ProviderError("cohere: HTTP 402: trial limit"), "402"),
        (ProviderError("cohere: server error 503"), "503"),
    ],
)
async def test_main_failure_falls_back_to_local(failure, reason):
    main, local = FakeReranker([failure]), FakeReranker([[3.0, 1.0, 2.0]])
    r = await FallbackReranker(main, local, timeout_s=1).rerank("cat", DOCS)
    assert r.used == "local"
    assert r.scores == [3.0, 1.0, 2.0]
    assert reason in r.fallback_reason
    assert local.calls == [("cat", DOCS)]


async def test_slow_main_is_cut_off_by_the_short_timeout():
    main, local = FakeReranker(delay_s=5), FakeReranker([[1.0, 2.0, 3.0]])
    loop = asyncio.get_running_loop()
    start = loop.time()
    r = await FallbackReranker(main, local, timeout_s=0.05).rerank("q", DOCS)
    assert loop.time() - start < 2  # never waits for the slow API
    assert (r.used, r.scores) == ("local", [1.0, 2.0, 3.0])
    assert "timeout" in r.fallback_reason


async def test_wrong_number_of_scores_counts_as_failure():
    main, local = FakeReranker([[0.5]]), FakeReranker([[1.0, 2.0, 3.0]])
    r = await FallbackReranker(main, local, timeout_s=1).rerank("q", DOCS)
    assert r.used == "local"
    assert "3" in r.fallback_reason


async def test_both_failing_means_no_rerank_not_an_error():
    main = FakeReranker([RateLimited("429")])
    local = FakeReranker([ProviderError("local re-ranker model not downloaded")])
    r = await FallbackReranker(main, local, timeout_s=1).rerank("q", DOCS)
    assert r.used == "none"
    assert r.scores is None
    assert "429" in r.fallback_reason and "not downloaded" in r.fallback_reason


async def test_no_main_goes_straight_to_local():
    local = FakeReranker([[1.0, 0.0, 0.5]])
    r = await FallbackReranker(None, local, timeout_s=1).rerank("q", DOCS)
    assert r.used == "local"


async def test_empty_docs_skip_reranking():
    main = FakeReranker()
    r = await FallbackReranker(main, FakeReranker(), timeout_s=1).rerank("q", [])
    assert (r.used, r.scores) == ("none", [])
    assert main.calls == []


# --- Cohere client (MockTransport, no quota) ---


def _cohere(handler, key="co_test") -> CohereReranker:
    return CohereReranker(
        "rerank-v5.0-fast", key, timeout=2, transport=httpx.MockTransport(handler)
    )


async def test_cohere_request_shape_and_scores_back_in_input_order():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        # Cohere sorts by relevance: best first, `index` = position in our list
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": 2, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.5},
                    {"index": 1, "relevance_score": 0.1},
                ],
                "meta": {"billed_units": {"search_units": 1}},
            },
        )

    scores = await _cohere(handler).rerank("cat", DOCS)
    assert seen["url"] == "https://api.cohere.com/v2/rerank"
    assert seen["auth"] == "Bearer co_test"
    assert seen["body"] == {"model": "rerank-v5.0-fast", "query": "cat", "documents": DOCS}
    assert scores == [0.5, 0.1, 0.9]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(429), RateLimited),
        (httpx.Response(402, json={"message": "trial limit"}), ProviderError),
        (httpx.Response(503), ProviderError),
        (httpx.Response(200, json={"oops": 1}), ProviderError),
        (
            httpx.Response(200, json={"results": [{"index": 0, "relevance_score": 1}]}),
            ProviderError,
        ),
        (
            httpx.Response(200, json={"results": [{"index": 9, "relevance_score": 1}]}),
            ProviderError,
        ),
    ],
)
async def test_cohere_failures_are_typed_errors(response, error):
    with pytest.raises(error):
        await _cohere(lambda r: response).rerank("q", DOCS)


async def test_cohere_failure_falls_back_to_local_end_to_end():
    local = FakeReranker([[1.0, 2.0, 3.0]])
    main = _cohere(lambda r: httpx.Response(402, json={"message": "trial limit"}))
    r = await FallbackReranker(main, local, timeout_s=1).rerank("q", DOCS)
    assert (r.used, r.scores) == ("local", [1.0, 2.0, 3.0])
    assert "cohere: 402" not in r.fallback_reason  # label is the provider, reason has HTTP code
    assert "HTTP 402" in r.fallback_reason


async def test_cohere_without_key_fails_fast():
    calls = []
    with pytest.raises(ProviderError, match="API key"):
        await _cohere(lambda r: calls.append(r) or httpx.Response(200), key=None).rerank("q", DOCS)
    assert calls == []


# --- local ONNX ---


async def test_local_without_model_files_is_a_provider_error(tmp_path):
    with pytest.raises(ProviderError, match="download_models"):
        await LocalOnnxReranker(tmp_path / "missing").rerank("q", ["d"])


@pytest.mark.slow
@pytest.mark.skipif(
    not (DEFAULT_LOCAL_DIR / "model.onnx").exists(),
    reason="local re-ranker not downloaded (uv run python scripts/download_models.py)",
)
async def test_local_model_runs_on_cpu_and_ranks_sensibly():
    local = LocalOnnxReranker(DEFAULT_LOCAL_DIR)
    scores = await local.rerank(
        "How long should I charge the headset?",
        [
            "Charge the headset for two hours before first use.",
            "Blend c-a-t into cat by saying each sound.",
            "Refunds are paid within 14 days.",
        ],
    )
    assert len(scores) == 3
    assert scores[0] == max(scores)
