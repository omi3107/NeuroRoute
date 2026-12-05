"""Temporary per-request index for an uploaded document (T-04.02).

The upload is chunked and embedded like a knowledge-base file (same chunker,
same `_store`), but its rows are marked `ephemeral` with the request's id, so
normal app search never sees them and they are deleted when the request ends.
No context notes (saves a model call per chunk on a one-off file).
"""

import hashlib

from neuroroute.db.pool import Database
from neuroroute.providers.base import Embedder, EmbedDoc, ProviderError
from neuroroute.rag.chunking import chunk_document
from neuroroute.rag.ingest import _store
from neuroroute.rag.parsing import ParsedDoc

# Leftovers older than this (e.g. the server died mid-request) are swept too.
STALE_AFTER = "1 hour"


async def _pool(db: Database):
    if db.pool is None:
        await db.open()
    if db.pool is None:
        raise ProviderError("doc_read: database unavailable")
    return db.pool


async def index_upload(
    db: Database,
    embedder: Embedder,
    app_id: str,
    upload_id: str,
    doc: ParsedDoc,
    filename: str,
) -> int:
    """Chunk + embed + store the upload. Returns the number of child chunks."""
    parents = [p for p in chunk_document(doc) if p.children]
    children = [c for p in parents for c in p.children]
    if not children:
        return 0
    vectors = await embedder.embed_documents(
        [EmbedDoc(p.section, c) for p in parents for c in p.children]
    )
    text = "\n".join(c for c in children)
    pool = await _pool(db)
    async with pool.acquire() as conn:
        await _store(
            conn,
            app_id=app_id,
            source=filename,
            title=doc.title,
            # unique per request: two users may upload the same file at once
            content_hash=f"upload:{upload_id}:{hashlib.sha256(text.encode()).hexdigest()}",
            doc_meta={"upload": True},
            chunk_meta={"source": filename, "app": app_id, "title": doc.title, "upload": True},
            parents=parents,
            vectors=vectors,
            notes=[""] * len(children),
            upload_id=upload_id,
        )
    return len(children)


async def remove_upload(db: Database, upload_id: str) -> None:
    """Delete this request's upload (chunks go with it: ON DELETE CASCADE) and
    any stale leftovers. Never raises: cleanup must not fail the answer."""
    try:
        pool = await _pool(db)
        await pool.execute(
            f"""DELETE FROM documents WHERE ephemeral
                AND (request_id = $1::uuid OR created_at < now() - interval '{STALE_AFTER}')""",
            upload_id,
        )
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("could not remove upload %s", upload_id)
