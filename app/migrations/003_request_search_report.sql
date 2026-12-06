-- Vetted search result (verified / unverified facts, verdict, every candidate with its reason) shown to the admin.
ALTER TABLE aircraft_requests ADD COLUMN IF NOT EXISTS search_report JSONB;
