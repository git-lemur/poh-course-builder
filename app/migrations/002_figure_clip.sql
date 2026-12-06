-- PDF-space crop rectangle [x0,y0,x1,y1] of each figure, used to snap hotspots to real label text positions.
ALTER TABLE figures ADD COLUMN IF NOT EXISTS clip JSONB;
