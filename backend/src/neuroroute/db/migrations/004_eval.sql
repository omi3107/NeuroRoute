-- Eval harness results (SPEC-06).

CREATE TABLE IF NOT EXISTS eval_runs (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name         text NOT NULL,
    split        text NOT NULL,                  -- train / test
    systems      text[] NOT NULL,                -- e.g. {neuroroute,fixed_a,fixed_b}
    config       jsonb NOT NULL DEFAULT '{}',
    summary      jsonb,
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);

CREATE TABLE IF NOT EXISTS eval_results (
    id            bigserial PRIMARY KEY,
    run_id        uuid NOT NULL REFERENCES eval_runs (id) ON DELETE CASCADE,
    item_id       text NOT NULL,
    system        text NOT NULL,
    correct       boolean,
    score         real,
    confidence    real,
    cost_usd_est  double precision,
    ms            integer,
    tokens_in     integer,
    tokens_out    integer,
    escalations   integer NOT NULL DEFAULT 0,
    answer        text,
    details       jsonb NOT NULL DEFAULT '{}',
    created_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, item_id, system)
);
