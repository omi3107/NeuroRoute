"""Disk cache in front of any Embedder, so free-tier embedding quota is spent
once per text (SPEC-03 story 12).

SQLite file (stdlib, one file). Key = hash of model, dim, kind, title and text,
so a new model or dim never reuses old vectors. Misses are sent in batches and
each batch is saved as soon as it returns: if a later batch fails (e.g. 429),
re-running resumes where it stopped.
"""

import hashlib
import json
import sqlite3
from pathlib import Path

from neuroroute.providers.base import Embedder, EmbedDoc


class CachedEmbedder:
    def __init__(self, inner: Embedder, path: Path, *, batch_size: int = 100):
        self._inner = inner
        self.model_id = inner.model_id
        self.dim = inner.dim
        self._batch = batch_size
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vec TEXT)")

    def _key(self, kind: str, title: str, text: str) -> str:
        raw = json.dumps([self.model_id, self.dim, kind, title, text])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _get(self, keys: list[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        for i in range(0, len(keys), 500):  # SQLite caps bound parameters
            part = keys[i : i + 500]
            rows = self._db.execute(
                f"SELECT key, vec FROM vectors WHERE key IN ({','.join('?' * len(part))})", part
            )
            found.update((k, json.loads(v)) for k, v in rows)
        return found

    def _put(self, items: list[tuple[str, list[float]]]) -> None:
        with self._db:
            self._db.executemany(
                "INSERT OR REPLACE INTO vectors VALUES (?, ?)",
                [(k, json.dumps(v)) for k, v in items],
            )

    async def embed_documents(self, docs: list[EmbedDoc]) -> list[list[float]]:
        keys = [self._key("doc", d.title, d.text) for d in docs]
        found = self._get(keys)
        missing: dict[str, EmbedDoc] = {}  # dedupe: same text embedded once
        for k, d in zip(keys, docs, strict=True):
            if k not in found:
                missing.setdefault(k, d)
        todo = list(missing.items())
        for i in range(0, len(todo), self._batch):
            batch = todo[i : i + self._batch]
            vectors = await self._inner.embed_documents([d for _, d in batch])
            fresh = [(k, v) for (k, _), v in zip(batch, vectors, strict=True)]
            self._put(fresh)
            found.update(fresh)
        return [found[k] for k in keys]

    async def embed_query(self, text: str) -> list[float]:
        key = self._key("query", "", text)
        hit = self._get([key])
        if key in hit:
            return hit[key]
        vec = await self._inner.embed_query(text)
        self._put([(key, vec)])
        return vec

    def close(self) -> None:
        self._db.close()
