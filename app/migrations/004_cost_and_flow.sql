-- Cost-aware pipeline: local document analysis (cached by content hash), admin section selection,
-- per-section LLM result cache, and grouped teaching-flow units.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS sha256 TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS analysis JSONB;
ALTER TABLE courses ADD COLUMN IF NOT EXISTS selection JSONB;
ALTER TABLE courses ADD COLUMN IF NOT EXISTS gen_state TEXT NOT NULL DEFAULT 'generated';
ALTER TABLE courses ADD COLUMN IF NOT EXISTS source_course_id INT;
ALTER TABLE units ADD COLUMN IF NOT EXISTS group_title TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS llm_cache (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    result JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
