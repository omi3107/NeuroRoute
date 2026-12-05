-- Semantic cache (T-05.05): keep the answer's numbered sources, so a cached
-- answer's [1], [2] citations still point somewhere.
ALTER TABLE semantic_cache ADD COLUMN IF NOT EXISTS sources jsonb NOT NULL DEFAULT '[]'::jsonb;
