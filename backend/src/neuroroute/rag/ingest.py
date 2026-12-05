"""Ingestion (T-03.01): load a folder of docs for one app into Postgres.

    parse -> parent/child chunks -> context notes (T-03.06, optional) -> embed children
    -> store (one transaction per file)

Run from backend/ (uses DATABASE_URL and GEMINI_API_KEY from .env):
    uv run python -m neuroroute.rag.ingest --app venturexr_tutor path/to/folder [--sample]
    uv run python -m neuroroute.rag.ingest --all     # sample KB for every app

Each file is identified by (app, path inside the folder). Re-running replaces
that file's document and chunks, so nothing is duplicated. Embeddings go
through a disk cache, so re-runs cost no quota for unchanged text.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import asyncpg

from neuroroute.db.traces import strip_nul
from neuroroute.providers.base import Embedder, EmbedDoc
from neuroroute.rag.chunking import Parent, chunk_document
from neuroroute.rag.context_notes import ContextNoter
from neuroroute.rag.parsing import SUPPORTED, parse_file

DEFAULT_CACHE = Path(__file__).resolve().parents[3] / ".cache" / "embeddings.sqlite"
NOTES_CACHE = DEFAULT_CACHE.with_name("context_notes.sqlite")
SAMPLE_KB = Path(__file__).resolve().parents[3] / "kb"  # backend/kb/<app_id>/ (T-03.07)


@dataclass
class IngestReport:
    documents: int = 0
    parents: int = 0
    children: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (source, reason)


def _vector(v: list[float]) -> str:
    return "[" + ",".join(repr(x) for x in v) + "]"  # pgvector text form


def _files(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED)


async def _store(
    conn: asyncpg.Connection,
    *,
    app_id: str,
    source: str,
    title: str,
    content_hash: str,
    doc_meta: dict,
    chunk_meta: dict,
    parents: list[Parent],
    vectors: list[list[float]],
    notes: list[str],
    upload_id: str | None = None,
) -> None:
    """`upload_id` set = a temporary upload (T-04.02): rows are marked ephemeral
    with that id and nothing older is replaced."""
    license_ = doc_meta.get("license")
    ephemeral = upload_id is not None
    async with conn.transaction():
        if not ephemeral:
            # Replace: the old version of this file (same path) or the same content
            # stored under another path (UNIQUE app_id, content_hash).
            await conn.execute(
                """DELETE FROM documents WHERE app_id = $1 AND NOT ephemeral
                   AND (source = $2 OR content_hash = $3)""",
                app_id,
                source,
                content_hash,
            )
            # cached answers may quote the old text (T-05.05): drop the app's cache
            await conn.execute("DELETE FROM semantic_cache WHERE app_id = $1", app_id)
        doc_id = await conn.fetchval(
            """INSERT INTO documents
                   (app_id, title, source, license, content_hash, metadata, ephemeral, request_id)
               VALUES ($1, $2, $3, $4, $5, $6, $7, $8::uuid) RETURNING id""",
            app_id,
            title,
            source,
            str(license_) if license_ is not None else None,
            content_hash,
            json.dumps(strip_nul(doc_meta)),
            ephemeral,
            upload_id,
        )
        vec = iter(vectors)
        note = iter(notes)
        position = 0  # reading order inside the document (parents and children)
        for p in parents:
            meta = {**chunk_meta, "section": p.section}
            parent_id = await conn.fetchval(
                """INSERT INTO chunks
                       (document_id, app_id, content, metadata, ephemeral, request_id)
                   VALUES ($1, $2, $3, $4, $5, $6::uuid) RETURNING id""",
                doc_id,
                app_id,
                strip_nul(p.content),
                json.dumps({**meta, "kind": "parent", "position": position}),
                ephemeral,
                upload_id,
            )
            position += 1
            await conn.executemany(
                """INSERT INTO chunks (document_id, parent_id, app_id, content, embedding,
                                      metadata, ephemeral, request_id)
                   VALUES ($1, $2, $3, $4, $5::vector, $6, $7, $8::uuid)""",
                [
                    (
                        doc_id,
                        parent_id,
                        app_id,
                        strip_nul(child),
                        _vector(next(vec)),
                        json.dumps(
                            {
                                **meta,
                                "kind": "child",
                                "position": position + i,
                                **({"context_note": n} if (n := next(note)) else {}),
                            }
                        ),
                        ephemeral,
                        upload_id,
                    )
                    for i, child in enumerate(p.children)
                ],
            )
            position += len(p.children)


async def ingest_folder(
    conn: asyncpg.Connection,
    embedder: Embedder,
    app_id: str,
    folder: Path,
    *,
    sample: bool = False,
    noter: ContextNoter | None = None,
) -> IngestReport:
    """Ingest every .md/.txt/.pdf under `folder` for `app_id`. A file that can't
    be parsed (or has no text) is skipped and reported; an embedding failure
    stops the run (re-run to resume: done batches are cached)."""
    report = IngestReport()
    for path in _files(folder):
        source = path.relative_to(folder).as_posix()
        try:
            doc = parse_file(path)
        except Exception as e:  # noqa: BLE001 - one bad file must not stop the rest
            report.skipped.append((source, f"cannot parse: {type(e).__name__}: {e}"))
            continue
        parents = [p for p in chunk_document(doc) if p.children]
        if not parents:
            report.skipped.append((source, "no text"))
            continue

        doc_meta = dict(doc.meta)
        modified = datetime.fromtimestamp(path.stat().st_mtime, UTC).date().isoformat()
        chunk_meta = {
            "source": source,
            "app": app_id,
            "date": str(doc_meta.get("date") or modified),
            "sample": sample or bool(doc_meta.get("sample")),
            "title": doc.title,
        }
        notes: list[str] = []
        for p in parents:
            if noter is None:
                notes += [""] * len(p.children)
            else:
                notes += await noter.notes(doc.title, p.section, p.content, p.children)
        children = [child for p in parents for child in p.children]
        # the note is embedded in front of its chunk; the stored text stays as written
        vectors = await embedder.embed_documents(
            [
                EmbedDoc(p.section, f"{n}\n\n{c}" if n else c)
                for p, c, n in zip(
                    [p for p in parents for _ in p.children], children, notes, strict=True
                )
            ]
        )
        await _store(
            conn,
            app_id=app_id,
            source=source,
            title=doc.title,
            content_hash=hashlib.sha256(path.read_bytes()).hexdigest(),
            doc_meta=doc_meta,
            chunk_meta=chunk_meta,
            parents=parents,
            vectors=vectors,
            notes=notes,
        )
        report.documents += 1
        report.parents += len(parents)
        report.children += len(vectors)
    return report


def kb_folders(kb: Path, apps: Iterable[str]) -> list[tuple[str, Path]]:
    """(app_id, folder) for every configured app that has a folder in `kb`."""
    return [(app, kb / app) for app in apps if (kb / app).is_dir()]


def main(argv: list[str] | None = None) -> None:
    from neuroroute.config import Secrets, load_config
    from neuroroute.providers.registry import build_registry
    from neuroroute.rag.embed_cache import CachedEmbedder

    ap = argparse.ArgumentParser(
        description="Load docs (.md .txt .pdf) for one app, or the sample KB for all apps."
    )
    ap.add_argument("--app", help="app id from config (apps.*)")
    ap.add_argument("folder", type=Path, nargs="?")
    ap.add_argument(
        "--all", action="store_true", help=f"load {SAMPLE_KB}/<app_id>/ for every app (T-03.07)"
    )
    ap.add_argument("--sample", action="store_true", help='label every doc "sample" (D12)')
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE, help="embedding cache file")
    ap.add_argument("--no-notes", action="store_true", help="skip contextual chunk notes")
    args = ap.parse_args(argv)

    config = load_config()
    if args.all and (args.app or args.folder):
        raise SystemExit("--all loads every app's folder; don't also give --app or a folder")
    if args.all:
        jobs = kb_folders(SAMPLE_KB, config.apps)
        if not jobs:
            raise SystemExit(f"no app folders in {SAMPLE_KB}")
    else:
        if not args.app or args.folder is None:
            raise SystemExit("give --app and a folder, or --all")
        if args.app not in config.apps:
            raise SystemExit(f"unknown app '{args.app}' (known: {', '.join(config.apps)})")
        if not args.folder.is_dir():
            raise SystemExit(f"not a folder: {args.folder}")
        jobs = [(args.app, args.folder)]
    secrets = Secrets()
    if not secrets.database_url:
        raise SystemExit("DATABASE_URL is not set (see .env.example)")
    registry = build_registry(config, secrets)
    embedder = CachedEmbedder(registry.embedder, args.cache)
    noter = None
    if config.rag.context_notes and not args.no_notes:
        noter = ContextNoter(config, registry, NOTES_CACHE)

    async def run() -> list[tuple[str, IngestReport]]:
        conn = await asyncpg.connect(secrets.database_url.get_secret_value())
        try:
            return [
                (
                    app,
                    await ingest_folder(
                        conn, embedder, app, folder, sample=args.sample, noter=noter
                    ),
                )
                for app, folder in jobs
            ]
        finally:
            await conn.close()

    try:
        reports = asyncio.run(run())
    finally:
        embedder.close()
        if noter is not None:
            noter.close()
    for app, report in reports:
        for source, reason in report.skipped:
            print(f"skipped {app}/{source}: {reason}", file=sys.stderr)
        print(
            f"{app}: {report.documents} documents, {report.parents} parents, "
            f"{report.children} children"
        )
    if noter is not None:
        print(f"context notes: {noter.calls} LLM calls, {noter.failed} failed (re-run to fill)")


if __name__ == "__main__":
    main()
