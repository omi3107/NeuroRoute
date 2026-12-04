-- Requests and their traces (SPEC-01).
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS requests (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    app_id          text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    input_text      text,
    input_types     text[] NOT NULL DEFAULT '{}',
    answer          text,
    confidence      real,
    low_confidence  boolean,
    status          text NOT NULL DEFAULT 'ok',      -- ok / error / budget_stop
    cost_usd_est    double precision,                -- shadow cost (D19)
    total_ms        integer,
    tokens_in       integer,
    tokens_out      integer
);
CREATE INDEX IF NOT EXISTS requests_app_created_idx ON requests (app_id, created_at DESC);

-- One row per request: the full step-by-step trace as JSONB.
CREATE TABLE IF NOT EXISTS traces (
    request_id   uuid PRIMARY KEY REFERENCES requests (id) ON DELETE CASCADE,
    profile      jsonb,
    plans        jsonb NOT NULL DEFAULT '[]',
    steps        jsonb NOT NULL DEFAULT '[]',
    escalations  jsonb NOT NULL DEFAULT '[]',
    created_at   timestamptz NOT NULL DEFAULT now()
);
