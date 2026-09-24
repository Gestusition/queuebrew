CREATE TABLE IF NOT EXISTS observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  recorded_at TEXT NOT NULL,
  arrivals INTEGER NOT NULL CHECK (arrivals >= 0),
  departures INTEGER NOT NULL CHECK (departures >= 0),
  occupancy INTEGER NOT NULL CHECK (occupancy >= 0),
  observed_wait_minutes REAL,
  source TEXT NOT NULL DEFAULT 'sensor',
  menu_category TEXT,
  service_seconds REAL,
  event_id TEXT
);
CREATE INDEX IF NOT EXISTS observations_recorded_at_idx
  ON observations(recorded_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS observations_event_id_idx
  ON observations(event_id) WHERE event_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS tickets (
  number INTEGER PRIMARY KEY AUTOINCREMENT,
  id TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL,
  called_at TEXT,
  completed_at TEXT,
  status TEXT NOT NULL DEFAULT 'waiting'
    CHECK (status IN ('waiting', 'called', 'completed', 'cancelled')),
  queue_at_arrival INTEGER NOT NULL DEFAULT 0,
  menu_category TEXT
);
CREATE INDEX IF NOT EXISTS tickets_status_created_idx
  ON tickets(status, created_at, number);

CREATE TABLE IF NOT EXISTS push_subscriptions (
  ticket_id TEXT NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
  endpoint TEXT PRIMARY KEY,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  created_at TEXT NOT NULL
);
