CREATE TABLE IF NOT EXISTS observations (
  id BIGSERIAL PRIMARY KEY,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  arrivals INTEGER NOT NULL CHECK (arrivals >= 0),
  departures INTEGER NOT NULL CHECK (departures >= 0),
  occupancy INTEGER NOT NULL CHECK (occupancy >= 0),
  observed_wait_minutes NUMERIC(6,2),
  source TEXT NOT NULL DEFAULT 'sensor'
);

CREATE INDEX IF NOT EXISTS observations_recorded_at_idx ON observations (recorded_at DESC);
