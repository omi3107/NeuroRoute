"""Contextual chunk notes (T-03.06, D43): fake LLM + fake embedder (D25, D30),
Docker DB (D31)."""

import json

from neuroroute.providers.base import RateLimited
from neuroroute.providers.fakes import FakeEmbedder
from neuroroute.providers.registry import fake_registry
from neuroroute.rag.context_notes import ContextNoter
from neuroroute.rag.ingest import ingest_folder
from tests.test_ingest import APP, _chunks, conn  # noqa: F401 - fixture

DOC = "# Phonics Lesson 1\n\n## Blending\n\nSay each sound, then slide them together.\n"
NOTE = "From Phonics Lesson 1, Blending: how to join letter sounds into a word."


class _SpyEmbedder(FakeEmbedder):
    def __init__(self):
        super().__init__("fake", dim=768)
        self.texts: list[str] = []

    async def embed_documents(self, docs):
        self.texts += [d.text for d in docs]
        return await super().embed_documents(docs)


def _kb(tmp_path):
    folder = tmp_path / "kb"
    folder.mkdir()
    (folder / "phonics.md").write_text(DOC, encoding="utf-8")
    return folder


async def test_notes_are_embedded_stored_and_cached(conn, tmp_path, config):  # noqa: F811
    small = config.tiers["small"]
    reg = fake_registry(config, {small: [NOTE]}, default="should not be called")
    noter = ContextNoter(config, reg, tmp_path / "notes.sqlite")
    emb = _SpyEmbedder()
    folder = _kb(tmp_path)
    try:
        await ingest_folder(conn, emb, APP, folder, noter=noter)
        assert noter.calls == 1
        prompt = reg.model(small).calls[0][1].content
        assert "Document: Phonics Lesson 1" in prompt and "slide them together" in prompt

        [child] = [c for c in await _chunks(conn, "phonics.md") if c["parent_id"]]
        meta = json.loads(child["metadata"])
        assert meta["context_note"] == NOTE  # stored with the chunk
        assert child["content"].startswith("Say each sound")  # stored text unchanged
        assert emb.texts[0].startswith(NOTE)  # note embedded in front of the chunk

        # re-ingest with no changes: zero LLM calls (cache hit)
        await ingest_folder(conn, emb, APP, folder, noter=noter)
        assert noter.calls == 1
        assert len(reg.model(small).calls) == 1
    finally:
        noter.close()

    # a new noter on the same cache file also makes no calls
    again = ContextNoter(config, reg, tmp_path / "notes.sqlite")
    try:
        await ingest_folder(conn, emb, APP, folder, noter=again)
        assert again.calls == 0
    finally:
        again.close()


async def test_failed_note_is_empty_not_cached_and_filled_next_run(conn, tmp_path, config):  # noqa: F811
    helper, backups = config.helper, config.fallbacks["helper"]
    # the helper and all its fallbacks (D67) 429 on the first run
    script = {helper: [RateLimited("429"), NOTE]} | {b: [RateLimited("429")] for b in backups}
    reg = fake_registry(config, script)
    noter = ContextNoter(config, reg, tmp_path / "notes.sqlite")
    folder = _kb(tmp_path)
    try:
        await ingest_folder(conn, FakeEmbedder("fake", 768), APP, folder, noter=noter)
        assert noter.failed == 1
        [child] = [c for c in await _chunks(conn, "phonics.md") if c["parent_id"]]
        assert "context_note" not in child["metadata"]

        await ingest_folder(conn, FakeEmbedder("fake", 768), APP, folder, noter=noter)
        [child] = [c for c in await _chunks(conn, "phonics.md") if c["parent_id"]]
        assert NOTE in child["metadata"]
        assert noter.calls == 2
    finally:
        noter.close()


async def test_changed_chunk_gets_a_new_note(conn, tmp_path, config):  # noqa: F811
    reg = fake_registry(config, default=NOTE)
    noter = ContextNoter(config, reg, tmp_path / "notes.sqlite")
    folder = _kb(tmp_path)
    try:
        await ingest_folder(conn, FakeEmbedder("fake", 768), APP, folder, noter=noter)
        (folder / "phonics.md").write_text(DOC.replace("slide", "glide"), encoding="utf-8")
        await ingest_folder(conn, FakeEmbedder("fake", 768), APP, folder, noter=noter)
        assert noter.calls == 2
    finally:
        noter.close()


def test_config_flag_defaults_on(config):
    assert config.rag.context_notes is True
