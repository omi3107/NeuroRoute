-- Gateway hardening (SPEC-05): semantic cache, rate limits, per-app API keys.

CREATE TABLE IF NOT EXISTS semantic_cache (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id           text NOT NULL,
    embedding        vector({{EMBEDDING_DIM}}) NOT NULL,
    normalized_text  text NOT NULL,
    answer           text NOT NULL,
    confidence       real NOT NULL,
    request_id       uuid,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS semantic_cache_embedding_idx
    ON semantic_cache USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS semantic_cache_app_idx ON semantic_cache (app_id, created_at);

-- Fixed one-minute window counter, upsert-incremented per request.
CREATE TABLE IF NOT EXISTS rate_limits (
    app_id        text NOT NULL,
    window_start  timestamptz NOT NULL,
    count         integer NOT NULL DEFAULT 0,
    PRIMARY KEY (app_id, window_start)
);

-- Only the SHA-256 hash of each key is stored, never the key itself.
CREATE TABLE IF NOT EXISTS api_keys (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id      text NOT NULL,
    key_hash    text NOT NULL UNIQUE,
    label       text,
    active      boolean NOT NULL DEFAULT true,
    created_at  timestamptz NOT NULL DEFAULT now(),
    revoked_at  timestamptz
);
