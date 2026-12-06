-- v0.3: template/LLM origin per step, stage-1 outline, per-lesson generation state, token usage per job
ALTER TABLE steps ADD COLUMN IF NOT EXISTS origin TEXT NOT NULL DEFAULT 'llm';
ALTER TABLE courses ADD COLUMN IF NOT EXISTS outline JSONB;
ALTER TABLE lessons ADD COLUMN IF NOT EXISTS gen_state TEXT NOT NULL DEFAULT 'generated';
ALTER TABLE lessons ADD COLUMN IF NOT EXISTS source JSONB;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS usage JSONB;
