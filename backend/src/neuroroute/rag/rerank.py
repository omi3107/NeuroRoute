"""Re-ranking (T-03.03, D27): a cross-encoder reads question + chunk together and
scores how relevant the chunk is; much sharper than vector/keyword similarity.

Main = Cohere Rerank (D40) with a short timeout. On timeout, 429, 402/4xx, 5xx
or a bad reply, the local ONNX MiniLM-L6 cross-encoder runs
on CPU instead. If that fails too, the RRF order is kept: re-ranking never blocks
an answer. The result says which one ran, how long it took, and why it fell back.
"""

import asyncio
import functools
import math
import time
from dataclasses import dataclass
from pathlib import Path

from neuroroute.providers.base import ProviderError, Reranker

DEFAULT_LOCAL_DIR = Path(__file__).resolve().parents[3] / "models" / "ms-marco-MiniLM-L-6-v2"
MAX_TOKENS = 512  # MiniLM's limit for question + chunk


class LocalOnnxReranker:
    """ms-marco MiniLM-L6 cross-encoder, ONNX int8, CPU only (~23 MB).
    Files come from `scripts/download_models.py`; loaded once, on first use."""

    provider = "local"
    model_id = "ms-marco-MiniLM-L-6-v2"

    def __init__(self, model_dir: Path = DEFAULT_LOCAL_DIR, *, batch_size: int = 16):
        self._dir = Path(model_dir)
        self._batch = batch_size

    @functools.cached_property
    def _model(self):
        model, tok = self._dir / "model.onnx", self._dir / "tokenizer.json"
        if not model.exists() or not tok.exists():
            raise ProviderError(
                f"local re-ranker model not downloaded ({self._dir}); "
                "run: uv run python scripts/download_models.py",
                provider=self.provider,
                model_id=self.model_id,
            )
        import onnxruntime as ort  # local: heavy imports, only when used
        from tokenizers import Tokenizer

        tokenizer = Tokenizer.from_file(str(tok))
        tokenizer.enable_truncation(MAX_TOKENS)
        tokenizer.enable_padding()
        session = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
        return tokenizer, session, {i.name for i in session.get_inputs()}

    def _score(self, query: str, docs: list[str]) -> list[float]:
        import numpy as np

        tokenizer, session, names = self._model
        scores: list[float] = []
        for i in range(0, len(docs), self._batch):
            enc = tokenizer.encode_batch([(query, d) for d in docs[i : i + self._batch]])
            feed = {
                "input_ids": np.array([e.ids for e in enc], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in enc], dtype=np.int64),
            }
            (logits,) = session.run(["logits"], {k: v for k, v in feed.items() if k in names})
            scores += [float(x) for x in logits[:, 0]]
        return scores

    async def rerank(self, query: str, docs: list[str]) -> list[float]:
        # CPU work off the event loop, so other requests keep moving.
        return await asyncio.to_thread(self._score, query, docs)


def relevance(score: float, used: str) -> float:
    """A re-ranker score as 0-1 relevance (CRAG grade, D42). The local MiniLM gives
    raw logits -> sigmoid; Cohere already gives 0-1 (others are clamped)."""
    if used == "local":
        return 1 / (1 + math.exp(-max(min(score, 50.0), -50.0)))
    return min(max(score, 0.0), 1.0)


@dataclass
class RerankResult:
    scores: list[float] | None  # one per doc; None = not re-ranked (keep RRF order)
    used: str  # main provider ("cohere"; "fake" in tests) | "local" | "none"
    model_id: str | None
    ms: float
    fallback_reason: str | None = None


class FallbackReranker:
    def __init__(self, main: Reranker | None, local: Reranker | None, *, timeout_s: float):
        self._main = main
        self._local = local
        self._timeout = timeout_s

    async def _try(self, reranker: Reranker, query: str, docs: list[str], timeout: float | None):
        try:
            scores = await asyncio.wait_for(reranker.rerank(query, docs), timeout)
        except TimeoutError:
            return None, f"timeout after {timeout}s"
        except ProviderError as e:
            return None, str(e)
        except Exception as e:  # noqa: BLE001 - e.g. a broken model file: fall back
            return None, f"{type(e).__name__}: {e}"[:300]
        if len(scores) != len(docs):
            return None, f"expected {len(docs)} scores, got {len(scores)}"
        return scores, None

    async def rerank(self, query: str, docs: list[str]) -> RerankResult:
        start = time.perf_counter()

        def ms() -> float:
            return round((time.perf_counter() - start) * 1000, 2)

        if not docs:
            return RerankResult([], "none", None, ms())
        reasons: list[str] = []
        for reranker, timeout in ((self._main, self._timeout), (self._local, None)):
            if reranker is None:
                continue
            name = "local" if reranker is self._local else getattr(reranker, "provider", "main")
            scores, why = await self._try(reranker, query, docs, timeout)
            if scores is not None:
                reason = "; ".join(reasons) or None
                return RerankResult(scores, name, reranker.model_id, ms(), reason)
            reasons.append(f"{name}: {why}")
        return RerankResult(None, "none", None, ms(), "; ".join(reasons) or "no re-ranker")
