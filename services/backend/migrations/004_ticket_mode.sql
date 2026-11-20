ALTER TABLE tickets ADD COLUMN mode TEXT NOT NULL DEFAULT 'live'
  CHECK (mode IN ('live', 'simulation'));
CREATE INDEX IF NOT EXISTS tickets_mode_status_idx ON tickets(mode, status, created_at, number);
