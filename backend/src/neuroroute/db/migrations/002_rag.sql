-- RAG storage (SPEC-03): documents and parent/child chunks with
-- a vector column (meaning search) and a tsvector column (keyword search).
-- {{EMBEDDING_DIM}} is filled in from config by the migration runner.

CREATE TABLE IF NOT EXISTS documents (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id        text NOT NULL,
    title         text NOT NULL,
    source        text,
    license       text,
    content_hash  text NOT NULL,
    ephemeral     boolean NOT NULL DEFAULT false,   -- temporary upload index
    request_id    uuid,
    metadata      jsonb NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (app_id, content_hash)
);

CREATE TABLE IF NOT EXISTS chunks (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id   uuid NOT NULL REFERENCES documents (id) ON DELETE CASCADE,
    parent_id     uuid REFERENCES chunks (id) ON DELETE CASCADE,
    app_id        text NOT NULL,
    content       text NOT NULL,
    context_note  text,
    embedding     vector({{EMBEDDING_DIM}}),
    tsv           tsvector GENERATED ALWAYS AS (
                      to_tsvector('english', coalesce(context_note, '') || ' ' || content)
                  ) STORED,
    metadata      jsonb NOT NULL DEFAULT '{}',
    ephemeral     boolean NOT NULL DEFAULT false,
    request_id    uuid,
    created_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv_idx ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_app_idx ON chunks (app_id);
CREATE INDEX IF NOT EXISTS chunks_document_idx ON chunks (document_id);
