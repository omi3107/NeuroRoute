-- Final controller decision in the trace (T-01.06): {"kind": stop|budget_stop, "reason": ...}.
ALTER TABLE traces ADD COLUMN IF NOT EXISTS stop jsonb;
