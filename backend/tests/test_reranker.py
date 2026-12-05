"""Re-ranker (T-03.03, D27): HF Inference API main, local ONNX MiniLM fallback.
Fakes only (D25); the local model smoke test runs only if the model was downloaded."""

import asyncio
import json

import httpx
import pytest

from neuroroute.providers.base import ProviderError, RateLimited, Timeout
from neuroroute.providers.fakes import FakeReranker
from neuroroute.providers.http_clients import HFReranker
from neuroroute.rag.rerank import (
    DEFAULT_LOCAL_DIR,
    FallbackReranker,
    LocalOnnxReranker,
)

DOCS = ["the cat sat", "dogs bark loudly", "a cat and a dog"]


async def test_main_reranker_used_when_it_answers():
    main, local = FakeReranker([[0.1, 0.9, 0.5]]), FakeReranker()
    r = await FallbackReranker(main, local, timeout_s=1).rerank("q", DOCS)
    assert r.used == "hf"
    assert r.scores == [0.1, 0.9, 0.5]
    assert r.fallback_reason is None
    assert local.calls == []
    assert r.ms >= 0


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (RateLimited("hf: rate limited (429)"), "429"),
        (Timeout("hf: timed out"), "timed out"),
        (ProviderError("hf: server error 503"), "503"),  # cold start ("model loading")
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


# --- HF Inference API client (MockTransport, no quota) ---


def _hf(handler, token="hf_test") -> HFReranker:
    return HFReranker(
        "BAAI/bge-reranker-v2-m3", token, timeout=2, transport=httpx.MockTransport(handler)
    )


@pytest.mark.parametrize(
    "reply",
    [
        [{"label": "LABEL_0", "score": 0.9}, {"label": "LABEL_0", "score": 0.1}],
        [[{"label": "LABEL_0", "score": 0.9}], [{"label": "LABEL_0", "score": 0.1}]],
    ],
)
async def test_hf_sends_pairs_and_reads_scores(reply):
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json=reply)

    scores = await _hf(handler).rerank("how to blend", ["blend c-a-t", "refunds"])
    assert seen["url"] == (
        "https://router.huggingface.co/hf-inference/models/BAAI/bge-reranker-v2-m3"
    )
    assert seen["auth"] == "Bearer hf_test"
    assert seen["body"]["inputs"] == [
        {"text": "how to blend", "text_pair": "blend c-a-t"},
        {"text": "how to blend", "text_pair": "refunds"},
    ]
    assert scores == [0.9, 0.1]


async def test_hf_cold_start_and_bad_shapes_are_provider_errors():
    with pytest.raises(ProviderError):
        await _hf(lambda r: httpx.Response(503, json={"error": "loading"})).rerank("q", ["d"])
    with pytest.raises(ProviderError):
        await _hf(lambda r: httpx.Response(200, json={"oops": 1})).rerank("q", ["d"])
    with pytest.raises(RateLimited):
        await _hf(lambda r: httpx.Response(429)).rerank("q", ["d"])


async def test_hf_without_token_fails_fast():
    with pytest.raises(ProviderError, match="API key"):
        await _hf(lambda r: httpx.Response(200, json=[]), token=None).rerank("q", ["d"])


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
