-- Normalizer output in the trace (T-01.02): masked text + lang, length, has_pii.
ALTER TABLE traces ADD COLUMN IF NOT EXISTS normalized jsonb;
