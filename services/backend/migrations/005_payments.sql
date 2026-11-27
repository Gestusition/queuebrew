-- Staff press "Payment done" at the register once per paying customer or group.
-- Matched first in, first out to entrance counts, payments give measured waits and service times.
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  paid_at TEXT NOT NULL,
  party_size INTEGER NOT NULL DEFAULT 1 CHECK (party_size BETWEEN 1 AND 50),
  mode TEXT NOT NULL CHECK (mode IN ('live', 'simulation')),
  recorded_by TEXT,
  created_at TEXT NOT NULL,
  event_id TEXT
);
CREATE INDEX IF NOT EXISTS payments_mode_paid_at_idx ON payments(mode, paid_at, id);
CREATE UNIQUE INDEX IF NOT EXISTS payments_event_id_idx ON payments(event_id) WHERE event_id IS NOT NULL;
